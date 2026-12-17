"""Verified local vision extraction (Ollama) for reading one value off a screenshot.

The model only transcribes what it sees. It is never shown the expected value
and never decides a verdict: the adapter parses the text and compares it with
the API value in code.

Before any image is sent, ``verify()`` proves the inference is local:

1. the endpoint is a loopback address over plain HTTP (no remote host);
2. the port is listened on by ``ollama.exe`` and only on loopback addresses
   (no proxy, tunnel or other program, and not exposed to the network);
3. the model is installed locally, has the ``vision`` capability, and is not an
   Ollama cloud model (``:cloud`` / ``-cloud`` names, ``remote_host`` fields),
   which would forward the image to ollama.com.

Any failed or unverifiable check raises ``Blocked``. HTTP calls ignore proxy
environment variables (``trust_env=False``).
"""

from __future__ import annotations

import base64
import ipaddress
import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

import httpx

from bc_ai_testing.adapters.freefall.guard import Blocked

LOOPBACK_NAMES = frozenset({"127.0.0.1", "::1", "localhost"})
OLLAMA_PROCESS_NAMES = frozenset({"ollama.exe", "ollama"})

# (local address, owning process name) for each listener on a port.
ListenerProbe = Callable[[int], "list[tuple[str, str]] | None"]

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "label_visible": {"type": "boolean"},
        "value_readable": {"type": "boolean"},
        "value_text": {"type": ["string", "null"]},
        "dialog_visible": {"type": "boolean"},
    },
    "required": ["label_visible", "value_readable", "value_text", "dialog_visible"],
}


@dataclass(frozen=True)
class Verification:
    endpoint: str
    model: str
    model_digest: str
    ollama_version: str
    listeners: tuple[tuple[str, str], ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "endpoint": self.endpoint,
            "model": self.model,
            "model_digest": self.model_digest,
            "ollama_version": self.ollama_version,
            "listeners": [list(item) for item in self.listeners],
        }


@dataclass(frozen=True)
class Extraction:
    label_visible: bool
    value_readable: bool
    value_text: str | None
    dialog_visible: bool
    raw: str


# ------------------------------------------------------------------ listener probe
def _process_name(pid: int) -> str:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    first = out.strip().splitlines()[0] if out.strip() else ""
    return first.split('","')[0].strip('"').lower() if first.startswith('"') else ""


def windows_listeners(port: int) -> list[tuple[str, str]] | None:
    """Listening TCP sockets on ``port`` with their owning process (netstat)."""
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        ).stdout
        out6 = subprocess.run(
            ["netstat", "-ano", "-p", "TCPv6"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found: list[tuple[str, str]] = []
    for line in (out + "\n" + out6).splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[3].upper() != "LISTENING":
            continue
        local = parts[1]
        address, _, local_port = local.rpartition(":")
        if local_port != str(port):
            continue
        found.append((address.strip("[]"), _process_name(int(parts[4]))))
    return found


def _is_loopback(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


# ------------------------------------------------------------------ numbers
def parse_bc_number(text: str | None, decimal_separator: str = ".") -> Decimal | None:
    """Parse a number as BC displays it ("1,234.5", "-12", "0"). None if not a number."""
    if text is None:
        return None
    if decimal_separator not in {".", ","}:
        raise ValueError("decimal_separator must be '.' or ','")
    thousands = "," if decimal_separator == "." else "."
    cleaned = re.sub(r"[\s  ']", "", str(text)).replace(thousands, "")
    cleaned = cleaned.replace(decimal_separator, ".")
    if cleaned.endswith("-") and not cleaned.startswith("-"):
        cleaned = "-" + cleaned[:-1]
    if not re.fullmatch(r"-?\d+(\.\d+)?", cleaned):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def as_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


# ------------------------------------------------------------------ client
class LocalVisionClient:
    def __init__(
        self,
        endpoint: str,
        model: str,
        *,
        timeout_s: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
        listener_probe: ListenerProbe | None = None,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.model = model.strip()
        self._timeout_s = timeout_s
        self._transport = transport
        self._listener_probe = listener_probe or windows_listeners
        self._verified: Verification | None = None

    def _client(self, timeout: float) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.endpoint, timeout=timeout, trust_env=False, transport=self._transport
        )

    async def verify(self) -> Verification:
        if self._verified is not None:
            return self._verified
        parsed = urlparse(self.endpoint)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "http" or host not in LOOPBACK_NAMES:
            raise Blocked(
                f"vision endpoint must be http://127.0.0.1:<port> (loopback); got {self.endpoint!r}"
            )
        if parsed.path not in ("", "/") or parsed.username or parsed.query:
            raise Blocked("vision endpoint must be a bare http://127.0.0.1:<port>")
        if not self.model:
            raise Blocked("COMPUTER_USE_VISION_MODEL is not set")
        if re.search(r"(^|[:\-])cloud($|[:\-])", self.model.lower()):
            raise Blocked(f"model {self.model!r} is an Ollama cloud model; images would leave")
        port = parsed.port or 80

        listeners = self._listener_probe(port)
        if not listeners:
            raise Blocked(f"no verifiable listener on port {port}; local inference not proven")
        for address, process in listeners:
            if not _is_loopback(address):
                raise Blocked(
                    f"port {port} is listened on at {address} (not loopback): the model "
                    "server is reachable from the network"
                )
            if process not in OLLAMA_PROCESS_NAMES:
                raise Blocked(
                    f"port {port} is owned by {process or 'an unknown process'}, not ollama.exe"
                )

        try:
            async with self._client(15) as http:
                version = (await http.get("/api/version")).raise_for_status().json()
                tags = (await http.get("/api/tags")).raise_for_status().json()
                show = (
                    (await http.post("/api/show", json={"model": self.model}))
                    .raise_for_status()
                    .json()
                )
        except (httpx.HTTPError, ValueError) as exc:
            raise Blocked(f"local vision endpoint did not answer as Ollama: {exc}") from exc

        entry = next(
            (
                m
                for m in tags.get("models", [])
                if isinstance(m, dict) and self.model in (m.get("name"), m.get("model"))
            ),
            None,
        )
        if entry is None:
            raise Blocked(f"model {self.model!r} is not installed in the local Ollama")
        for source in (entry, show):
            if source.get("remote_host") or source.get("remote_model"):
                raise Blocked(f"model {self.model!r} is remote (Ollama cloud); images would leave")
        if not entry.get("size") or not entry.get("digest"):
            raise Blocked(f"model {self.model!r} has no local weights")
        capabilities = show.get("capabilities")
        if not isinstance(capabilities, list) or "vision" not in capabilities:
            raise Blocked(f"model {self.model!r} does not report the 'vision' capability")

        self._verified = Verification(
            endpoint=self.endpoint,
            model=self.model,
            model_digest=str(entry.get("digest")),
            ollama_version=str(version.get("version", "")),
            listeners=tuple(listeners),
        )
        return self._verified

    async def extract(self, jpeg: bytes, field: str) -> Extraction:
        """Transcribe the value of ``field``. Call ``verify()`` first."""
        if self._verified is None:
            raise Blocked("local vision endpoint not verified")
        label = " ".join(str(field).replace('"', "'").split())[:80]
        prompt = (
            "This is a screenshot of Microsoft Dynamics 365 Business Central. Find the field "
            f'labelled "{label}" on the page in front. Copy its value exactly as displayed, '
            "character for character. Do not calculate, round, convert or guess. If the label "
            "is not visible set label_visible to false; if the value cannot be read clearly set "
            "value_readable to false and value_text to null. Set dialog_visible to true if any "
            "dialog, error message or sign-in prompt covers the page. Answer in JSON."
        )
        body = {
            "model": self.model,
            "stream": False,
            "format": EXTRACTION_SCHEMA,
            "options": {"temperature": 0},
            "messages": [
                {"role": "user", "content": prompt, "images": [base64.b64encode(jpeg).decode()]}
            ],
        }
        try:
            async with self._client(self._timeout_s) as http:
                reply = (await http.post("/api/chat", json=body)).raise_for_status().json()
        except httpx.TimeoutException as exc:
            raise TimeoutError(f"local vision model timed out after {self._timeout_s:g} s") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise ValueError(f"local vision call failed: {exc}") from exc
        raw = str((reply.get("message") or {}).get("content") or "")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(f"local vision model did not return JSON: {raw[:200]!r}") from exc
        if not isinstance(data, dict):
            raise ValueError("local vision model returned non-object JSON")
        text = data.get("value_text")
        return Extraction(
            label_visible=data.get("label_visible") is True,
            value_readable=data.get("value_readable") is True,
            value_text=str(text) if isinstance(text, (str, int, float)) else None,
            dialog_visible=data.get("dialog_visible") is not False,  # unknown -> assume a dialog
            raw=raw[:500],
        )
