"""Local vision extraction (cu_read_value) with a fake Ollama (httpx.MockTransport).

No real model, no network, no desktop, no Business Central.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import httpx
import pytest

from bc_ai_testing.adapters.freefall import guard, vision
from bc_ai_testing.adapters.freefall.adapter import FreefallAdapter
from bc_ai_testing.core.execution_engine import ExecutionEngine
from bc_ai_testing.core.hybrid_verdict import hybrid_verdict
from bc_ai_testing.models.execution import StepResultStatus
from bc_ai_testing.models.execution import TestRunStatus as RunStatus
from bc_ai_testing.models.scenario import AdapterType
from tests.unit.test_freefall_adapter import (
    BC_WINDOW,
    FakeTransport,
    _context,
    _cu_settings,
    _gate,
    _ItemApi,
    _plan,
    _repo,
    _step,
)

ENDPOINT = "http://127.0.0.1:11434"
MODEL = "qwen2.5vl:3b"
LOCAL = [("127.0.0.1", "ollama.exe")]


class FakeOllama:
    def __init__(
        self,
        *,
        reply: dict[str, Any] | str | None = None,
        tags_extra: dict[str, Any] | None = None,
        show_extra: dict[str, Any] | None = None,
        installed: bool = True,
        capabilities: list[str] | None = None,
        down: bool = False,
    ) -> None:
        self.reply = (
            reply
            if reply is not None
            else {
                "label_visible": True,
                "value_readable": True,
                "value_text": "42",
                "dialog_visible": False,
            }
        )
        self.tags_extra = tags_extra or {}
        self.show_extra = show_extra or {}
        self.installed = installed
        self.capabilities = capabilities if capabilities is not None else ["completion", "vision"]
        self.down = down
        self.requests: list[tuple[str, dict[str, Any] | None]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.url.path, body))
        if self.down:
            raise httpx.ConnectError("connection refused")
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "0.13.0"})
        if request.url.path == "/api/tags":
            models = []
            if self.installed:
                models.append(
                    {
                        "name": MODEL,
                        "model": MODEL,
                        "size": 3_200_000_000,
                        "digest": "sha256:abc",
                        **self.tags_extra,
                    }
                )
            return httpx.Response(200, json={"models": models})
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": self.capabilities, **self.show_extra})
        if request.url.path == "/api/chat":
            content = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
            return httpx.Response(200, json={"message": {"role": "assistant", "content": content}})
        return httpx.Response(404)

    @property
    def paths(self) -> list[str]:
        return [path for path, _ in self.requests]


def _client(ollama: FakeOllama, *, endpoint=ENDPOINT, model=MODEL, listeners=LOCAL):
    return vision.LocalVisionClient(
        endpoint,
        model,
        transport=httpx.MockTransport(ollama.handler),
        listener_probe=lambda port: listeners,
    )


# ---------------------------------------------------------------- verification
@pytest.mark.asyncio
async def test_verify_accepts_a_local_vision_model_on_loopback() -> None:
    ollama = FakeOllama()
    verified = await _client(ollama).verify()
    assert verified.model_digest == "sha256:abc" and verified.ollama_version == "0.13.0"
    assert verified.listeners == (("127.0.0.1", "ollama.exe"),)
    assert "/api/chat" not in ollama.paths  # verification sends no image


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs, ollama_kwargs, message",
    [
        ({"endpoint": "http://10.0.0.5:11434"}, {}, "loopback"),
        ({"endpoint": "https://127.0.0.1:11434"}, {}, "loopback"),
        ({"endpoint": "http://ollama.example.com:11434"}, {}, "loopback"),
        ({"endpoint": "http://127.0.0.1:11434/proxy"}, {}, "bare"),
        ({"model": ""}, {}, "not set"),
        ({"model": "qwen3-vl:235b-cloud"}, {}, "cloud"),
        ({"model": "gpt-oss:cloud"}, {}, "cloud"),
        ({"listeners": []}, {}, "no verifiable listener"),
        ({"listeners": None}, {}, "no verifiable listener"),
        ({"listeners": [("0.0.0.0", "ollama.exe")]}, {}, "not loopback"),
        ({"listeners": [("127.0.0.1", "ollama.exe"), ("::", "ollama.exe")]}, {}, "not loopback"),
        ({"listeners": [("127.0.0.1", "python.exe")]}, {}, "not ollama"),
        ({}, {"down": True}, "did not answer"),
        ({}, {"installed": False}, "not installed"),
        ({}, {"tags_extra": {"remote_host": "https://ollama.com"}}, "remote"),
        ({}, {"show_extra": {"remote_model": "big-model"}}, "remote"),
        ({}, {"tags_extra": {"size": 0}}, "no local weights"),
        ({}, {"capabilities": ["completion"]}, "vision"),
    ],
)
async def test_verify_fails_closed(kwargs, ollama_kwargs, message) -> None:
    ollama = FakeOllama(**ollama_kwargs)
    with pytest.raises(guard.Blocked, match=message):
        await _client(ollama, **kwargs).verify()
    assert "/api/chat" not in ollama.paths


@pytest.mark.asyncio
async def test_extract_needs_verification_and_never_sends_an_expected_value() -> None:
    ollama = FakeOllama()
    client = _client(ollama)
    with pytest.raises(guard.Blocked):
        await client.extract(b"\xff\xd8x", "Inventory")
    await client.verify()
    result = await client.extract(b"\xff\xd8x", "Inventory")
    assert result.value_text == "42" and result.label_visible and not result.dialog_visible
    path, body = ollama.requests[-1]
    assert path == "/api/chat"
    assert body["options"] == {"temperature": 0} and body["stream"] is False
    assert body["format"] == vision.EXTRACTION_SCHEMA
    message = body["messages"][0]
    assert '"Inventory"' in message["content"] and len(message["images"]) == 1
    assert not any(ch.isdigit() for ch in message["content"].replace("365", ""))  # no value


@pytest.mark.asyncio
async def test_extract_bad_replies() -> None:
    client = _client(FakeOllama(reply="not json"))
    await client.verify()
    with pytest.raises(ValueError, match="JSON"):
        await client.extract(b"x", "Inventory")
    client = _client(
        FakeOllama(reply={"label_visible": True, "value_readable": True, "value_text": "1"})
    )
    await client.verify()
    assert (await client.extract(b"x", "Inventory")).dialog_visible is True  # unknown -> dialog


def test_parse_bc_number() -> None:
    assert vision.parse_bc_number("42") == Decimal("42")
    assert vision.parse_bc_number("1,234.50") == Decimal("1234.50")
    assert vision.parse_bc_number("-12") == Decimal("-12")
    assert vision.parse_bc_number("12-") == Decimal("-12")
    assert vision.parse_bc_number("1 234,5", ",") == Decimal("1234.5")
    assert vision.parse_bc_number("1.234,5", ",") == Decimal("1234.5")
    for bad in (None, "", "abc", "4 2x", "1.2.3", "∞"):
        assert vision.parse_bc_number(bad) is None
    assert vision.as_decimal(42.0) == Decimal("42.0") and vision.as_decimal(True) is None


# ---------------------------------------------------------------- adapter
READ = {
    "type": "cu_read_value",
    "name": "inventory",
    "field": "Inventory",
    "expected_from": "item.value.0.inventory",
}


def _vision_settings(tmp_path, **overrides):
    base = {
        "computer_use_model_egress": "none",
        "computer_use_vision_endpoint": ENDPOINT,
        "computer_use_vision_model": MODEL,
    }
    base.update(overrides)
    return _cu_settings(tmp_path, **base)


_WINDOW = {
    "type": "cu_window_title",
    "company_marker": "(NEWMKS)",
    "expect_in_title": ["IT005662"],
}


def _read_step(action: dict | None = None):
    return _step([_WINDOW, action or READ])


def _adapter(settings, transport, ollama, listeners=LOCAL):
    return FreefallAdapter(
        settings,
        transport_factory=lambda _s: transport,
        window_reader=lambda: BC_WINDOW,
        window_lister=lambda: [BC_WINDOW],
        window_raiser=lambda _hwnd: False,
        url_launcher=lambda url: None,
        vision_factory=lambda s: _client(ollama, listeners=listeners),
    )


@pytest.mark.asyncio
async def test_read_value_matching_api_passes_and_framework_decides(tmp_path) -> None:
    transport, ollama = FakeTransport(), FakeOllama()
    result = await _adapter(_vision_settings(tmp_path), transport, ollama).execute(
        _read_step(), _context()
    )
    assert result.success, result.error
    check = result.output["ui_checks"][0]
    assert check["outcome"] == "pass" and check["decided_by"] == "framework"
    assert check["parsed"] == "42" and check["expected"] == "42.0" and check["difference"] == "0.0"
    assert result.output["vision"]["model"] == MODEL
    assert "freefall_decide" not in transport.tools  # Freefall's model is never used
    assert check["evidence_sha256"] in {e["sha256"] for e in result.output["evidence"]}


@pytest.mark.asyncio
async def test_read_value_different_from_api_is_a_mismatch(tmp_path) -> None:
    ollama = FakeOllama(
        reply={
            "label_visible": True,
            "value_readable": True,
            "value_text": "41",
            "dialog_visible": False,
        }
    )
    result = await _adapter(_vision_settings(tmp_path), FakeTransport(), ollama).execute(
        _read_step(), _context()
    )
    assert not result.success and result.error.startswith("UI/API mismatch")
    assert result.output["ui_checks"][0]["outcome"] == "mismatch"
    assert "41" not in result.error and "42" not in result.error  # values stay in the report


@pytest.mark.asyncio
async def test_read_value_tolerance(tmp_path) -> None:
    ollama = FakeOllama(
        reply={
            "label_visible": True,
            "value_readable": True,
            "value_text": "42.004",
            "dialog_visible": False,
        }
    )
    adapter = _adapter(_vision_settings(tmp_path), FakeTransport(), ollama)
    assert (await adapter.execute(_read_step({**READ, "tolerance": 0.01}), _context())).success
    assert not (await adapter.execute(_read_step(), _context())).success


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    [
        {
            "label_visible": False,
            "value_readable": False,
            "value_text": None,
            "dialog_visible": False,
        },
        {
            "label_visible": True,
            "value_readable": False,
            "value_text": None,
            "dialog_visible": False,
        },
        {
            "label_visible": True,
            "value_readable": True,
            "value_text": "forty-two",
            "dialog_visible": False,
        },
    ],
)
async def test_unreadable_value_is_ambiguous_never_a_pass(tmp_path, reply) -> None:
    result = await _adapter(
        _vision_settings(tmp_path), FakeTransport(), FakeOllama(reply=reply)
    ).execute(_read_step(), _context())
    assert not result.success and result.output["ambiguous"] is True


@pytest.mark.asyncio
async def test_dialog_reported_by_local_model_blocks(tmp_path) -> None:
    ollama = FakeOllama(
        reply={
            "label_visible": True,
            "value_readable": True,
            "value_text": "42",
            "dialog_visible": True,
        }
    )
    result = await _adapter(_vision_settings(tmp_path), FakeTransport(), ollama).execute(
        _read_step(), _context()
    )
    assert result.output["blocked"] is True and "dialog" in result.error


@pytest.mark.asyncio
async def test_unverified_endpoint_blocks_before_any_capture(tmp_path) -> None:
    transport, ollama = FakeTransport(), FakeOllama()
    result = await _adapter(
        _vision_settings(tmp_path), transport, ollama, listeners=[("0.0.0.0", "ollama.exe")]
    ).execute(_read_step(), _context())
    assert result.output["blocked"] is True and "not loopback" in result.error
    # The endpoint is refused before any capture, and a failure frame is not saved
    # unless the Business Central window was already verified.
    assert transport.tools == []
    assert result.screenshots == []
    assert "/api/chat" not in ollama.paths  # nothing reached the model


@pytest.mark.asyncio
async def test_unconfigured_vision_blocks_before_freefall_starts(tmp_path) -> None:
    started: list = []
    adapter = FreefallAdapter(
        _cu_settings(tmp_path, computer_use_model_egress="none"),
        transport_factory=lambda s: started.append(s) or FakeTransport(),
    )
    result = await adapter.execute(_read_step(), _context())
    assert result.output["blocked"] is True and "COMPUTER_USE_VISION_ENDPOINT" in result.error
    assert started == []


@pytest.mark.asyncio
async def test_non_numeric_api_value_fails(tmp_path) -> None:
    ctx = _context()
    ctx.variables["item"]["value"][0]["inventory"] = "n/a"
    result = await _adapter(_vision_settings(tmp_path), FakeTransport(), FakeOllama()).execute(
        _read_step(), ctx
    )
    assert not result.success and "not a number" in result.error


@pytest.mark.asyncio
async def test_engine_run_gives_ui_pass_and_api_pass_with_local_vision(tmp_path) -> None:
    settings = _vision_settings(tmp_path)
    gate, approvals = _gate(settings, _repo(tmp_path))
    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={
            AdapterType.BC_API: _ItemApi(),
            AdapterType.COMPUTER_USE: _adapter(settings, FakeTransport(), FakeOllama()),
        },
    )
    plan = _plan([_WINDOW, READ])
    result = await engine.execute(plan)
    assert result.status == RunStatus.PASSED
    assert result.steps[1].status == StepResultStatus.PASSED
    assert result.steps[1].business_verification == "absent"
    assert hybrid_verdict(plan.steps, result.steps)["labels"] == ["UI PASS", "API PASS"]
