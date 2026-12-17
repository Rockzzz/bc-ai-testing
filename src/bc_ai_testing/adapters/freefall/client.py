"""Freefall MCP client: typed, read-only wrappers over the Freefall MCP tools.

Freefall (https://github.com/walidboulanouar/freefall) runs as a separate
process in its own environment (it pins an older ``mcp``). This module talks to
it over MCP stdio and never imports Freefall.

Only read-only tools are wrapped: ``freefall_observe``, ``freefall_decide`` and
``freefall_stop`` (cancel). The acting tools (``freefall_act``,
``freefall_run_task``, ``freefall_point``, ``freefall_set_mode``) are not
exposed. The tool schemas were taken from Freefall 0.2.0,
``src/freefall/mcp/__init__.py``.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

# Freefall tools this client may call. Anything else is refused before it is sent.
READONLY_TOOLS = frozenset({"freefall_observe", "freefall_decide", "freefall_stop"})
# Acting tools. Listed so tests can prove none of them is reachable.
ACTING_TOOLS = frozenset(
    {"freefall_act", "freefall_run_task", "freefall_point", "freefall_set_mode"}
)
# Freefall modes in which nothing is posted to the desktop.
NON_ACTING_MODES = frozenset({"dry-run", "guide"})

# Environment the Freefall process gets. Nothing else is inherited: no
# FREEFALL_CONFIRMATIONS, FREEFALL_DRIVE_ALLOWED or other safety overrides.
_BASE_ENV = (
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATH",
    "PATHEXT",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "HOME",
    "LANG",
)
# Cloud model keys Freefall reads (config.py in 0.2.0). Refused unless cloud
# egress is approved.
CLOUD_KEY_VARS = frozenset(
    {
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "CLAUDE_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENROUTER_API_KEY",
        "DEEPSEEK_API_KEY",
        "AI_GATEWAY_API_KEY",
        "OPENAI_COMPATIBLE_API_KEY",
        "TYPESAFE_API_KEY",
        "DASHSCOPE_API_KEY",
        "FREEFALL_DEXTER_KEY",
    }
)
# Freefall settings that loosen its own safety gate. Never passed.
_FORBIDDEN_PASSTHROUGH_PREFIX = "FREEFALL_"
_ALLOWED_FREEFALL_VARS = frozenset({"FREEFALL_PORT"})

DecisionKind = Literal["predicate", "choice", "score"]


class FreefallError(RuntimeError):
    """Freefall answered with an error, or the answer could not be read."""


class FreefallUnavailable(FreefallError):
    """Freefall is not configured or could not be started."""


@dataclass
class ToolResult:
    """One MCP tool result, reduced to what the adapter reads."""

    texts: list[str] = field(default_factory=list)
    images: list[tuple[str, str]] = field(default_factory=list)  # (mime type, base64)
    structured: Any = None
    is_error: bool = False


class FreefallTransport(Protocol):
    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult: ...

    async def aclose(self) -> None: ...


@dataclass
class Observation:
    seq: int | None
    label: str
    mode: str
    tasks: list[dict[str, Any]]
    jpeg_b64: str
    mime_type: str = "image/jpeg"

    @property
    def acting_mode(self) -> bool:
        return self.mode not in NON_ACTING_MODES


@dataclass
class Decision:
    """A question for ``freefall_decide`` (same fields as Freefall's model)."""

    name: str
    kind: DecisionKind
    instructions: str
    options: list[str] | None = None
    levels: int | None = None

    def as_args(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "instructions": self.instructions,
        }
        if self.options is not None:
            out["options"] = list(self.options)
        if self.levels is not None:
            out["levels"] = self.levels
        return out


def build_child_env(
    passthrough: list[str],
    *,
    allow_cloud_keys: bool,
    source: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Environment for the Freefall process: a short allowlist and nothing else."""
    source = os.environ if source is None else source
    env: dict[str, str] = {}
    for name in _BASE_ENV:
        if name in source:
            env[name] = source[name]
    for raw in passthrough:
        name = raw.strip().upper()
        if not name:
            continue
        if name in CLOUD_KEY_VARS:
            if not allow_cloud_keys:
                raise FreefallUnavailable(
                    f"{name} is not passed to Freefall: cloud model egress is not approved "
                    "(COMPUTER_USE_MODEL_EGRESS is not 'cloud')"
                )
        elif name.startswith(_FORBIDDEN_PASSTHROUGH_PREFIX) and name not in _ALLOWED_FREEFALL_VARS:
            raise FreefallUnavailable(
                f"{name} is not passed to Freefall: FREEFALL_* settings can weaken its safety gate"
            )
        if name in source:
            env[name] = source[name]
    return env


_MISSING = object()


def _field(obj: Any, *names: str) -> Any:
    """First attribute present under any spelling. mcp 1.x is camelCase
    (isError, structuredContent, mimeType); mcp 2.x is snake_case."""
    for name in names:
        value = getattr(obj, name, _MISSING)
        if value is not _MISSING:
            return value
    return _MISSING


def to_tool_result(result: Any) -> ToolResult:
    """Reduce an mcp CallToolResult (SDK 1.x or 2.x) to ToolResult. Fails closed:
    a result whose error flag cannot be found is an error, never a success."""
    is_error = _field(result, "is_error", "isError")
    content = _field(result, "content")
    if content is _MISSING:
        raise FreefallError("unrecognised MCP tool result (no content field)")
    structured = _field(result, "structured_content", "structuredContent")
    out = ToolResult(
        is_error=True if is_error is _MISSING else bool(is_error),
        structured=None if structured is _MISSING else structured,
    )
    if is_error is _MISSING:
        out.texts.append("MCP tool result has no error flag; treated as an error")
    for part in content or []:
        kind = _field(part, "type")
        if kind == "text":
            out.texts.append(str(_field(part, "text")))
        elif kind == "image":
            mime = _field(part, "mime_type", "mimeType")
            if mime is _MISSING:
                raise FreefallError("MCP image content has no mime type")
            out.images.append((str(mime), str(_field(part, "data"))))
    return out


class StdioTransport:
    """Starts ``freefall mcp`` and talks MCP over stdio (mcp SDK client)."""

    def __init__(self, command: str, args: list[str], env: dict[str, str]) -> None:
        if not command:
            raise FreefallUnavailable(
                "FREEFALL_MCP_COMMAND is not set; Freefall is not configured on this machine"
            )
        self._command = command
        self._args = list(args)
        self._env = env
        self._stack: AsyncExitStack | None = None
        self._session: Any = None

    async def _ensure(self) -> Any:
        if self._session is not None:
            return self._session
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        stack = AsyncExitStack()
        try:
            params = StdioServerParameters(command=self._command, args=self._args, env=self._env)
            read, write = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
        except BaseException as exc:
            await stack.aclose()
            if isinstance(exc, (KeyboardInterrupt, asyncio.CancelledError)):
                raise
            raise FreefallUnavailable(f"could not start Freefall MCP: {exc}") from exc
        self._stack = stack
        self._session = session
        return session

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        session = await self._ensure()
        return to_tool_result(await session.call_tool(name, arguments))

    async def aclose(self) -> None:
        stack, self._stack, self._session = self._stack, None, None
        if stack is not None:
            await stack.aclose()


def _json_values(result: ToolResult) -> list[Any]:
    values = []
    for text in result.texts:
        try:
            values.append(json.loads(text))
        except json.JSONDecodeError as exc:
            raise FreefallError(f"Freefall returned text that is not JSON: {text[:200]!r}") from exc
    return values


def _as_list(result: ToolResult) -> list[Any]:
    """FastMCP returns a list either as structured ``{"result": [...]}`` or one text per item."""
    if isinstance(result.structured, dict) and isinstance(result.structured.get("result"), list):
        return list(result.structured["result"])
    values = _json_values(result)
    if len(values) == 1 and isinstance(values[0], list):
        return values[0]
    return values


class FreefallClient:
    """Read-only Freefall MCP client. One instance per adapter step."""

    def __init__(self, transport: FreefallTransport, *, timeout_s: float = 30.0) -> None:
        self._transport = transport
        self._timeout_s = timeout_s
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FreefallClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._transport.aclose()

    async def _call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        if name not in READONLY_TOOLS:
            raise PermissionError(
                f"{name} is not a read-only Freefall tool; desktop actions are disabled"
            )
        record: dict[str, Any] = {"tool": name}
        self.calls.append(record)
        try:
            async with asyncio.timeout(self._timeout_s):
                result = await self._transport.call_tool(name, arguments)
        except TimeoutError:
            record["outcome"] = "timeout"
            if name != "freefall_stop":
                await self.stop_quietly()
            raise FreefallError(f"{name} timed out after {self._timeout_s:g} s") from None
        except asyncio.CancelledError:
            record["outcome"] = "cancelled"
            if name != "freefall_stop":
                await asyncio.shield(self.stop_quietly())
            raise
        except FreefallError:
            record["outcome"] = "error"
            raise
        except Exception as exc:  # noqa: BLE001 - transport failures become FreefallError
            record["outcome"] = "error"
            raise FreefallError(f"{name} failed: {exc}") from exc
        if result.is_error:
            record["outcome"] = "error"
            message = " ".join(result.texts).strip() or "unknown error"
            raise FreefallError(f"{name}: {message[:500]}")
        record["outcome"] = "ok"
        return result

    async def observe(self) -> Observation:
        result = await self._call("freefall_observe", {})
        values = [v for v in _json_values(result) if isinstance(v, dict)]
        if not values or not result.images:
            raise FreefallError("freefall_observe returned no state or no image")
        state = values[0]
        mime, data = result.images[0]
        mode = state.get("mode")
        if not isinstance(mode, str) or not mode:
            raise FreefallError("freefall_observe returned no mode")
        seq = state.get("seq")
        tasks = state.get("tasks")
        return Observation(
            seq=seq if isinstance(seq, int) else None,
            label=str(state.get("label") or ""),
            mode=mode,
            tasks=tasks if isinstance(tasks, list) else [],
            jpeg_b64=data,
            mime_type=mime,
        )

    async def decide(self, questions: list[Decision]) -> list[dict[str, Any]]:
        if not questions:
            raise ValueError("decide needs at least one question")
        result = await self._call(
            "freefall_decide", {"questions": [q.as_args() for q in questions]}
        )
        answers = [a for a in _as_list(result) if isinstance(a, dict)]
        by_name = {a.get("name"): a for a in answers}
        missing = [q.name for q in questions if q.name not in by_name]
        if missing:
            raise FreefallError(f"freefall_decide gave no answer for: {', '.join(missing)}")
        return [by_name[q.name] for q in questions]

    async def stop(self) -> dict[str, Any]:
        result = await self._call("freefall_stop", {})
        values = _json_values(result)
        return values[0] if values and isinstance(values[0], dict) else {}

    async def stop_quietly(self) -> None:
        """Best-effort cancel after a timeout or interruption."""
        try:
            async with asyncio.timeout(5):
                await self.stop()
        except Exception:  # noqa: BLE001 - nothing more to do; the caller reports the first error
            pass
