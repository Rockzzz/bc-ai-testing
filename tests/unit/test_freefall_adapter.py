"""Read-only Freefall (computer_use) adapter with a fake MCP transport.

No Freefall install, no desktop, no browser, no Business Central, no network,
no model calls. Every Freefall answer below is mocked.
"""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import pytest

from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter
from bc_ai_testing.adapters.freefall import guard
from bc_ai_testing.adapters.freefall.adapter import CU_READONLY_ACTIONS, FreefallAdapter
from bc_ai_testing.adapters.freefall.client import (
    ACTING_TOOLS,
    CLOUD_KEY_VARS,
    Decision,
    FreefallClient,
    FreefallError,
    FreefallUnavailable,
    StdioTransport,
    ToolResult,
    build_child_env,
)
from bc_ai_testing.core.execution_engine import ExecutionEngine
from bc_ai_testing.core.hybrid_verdict import hybrid_verdict
from bc_ai_testing.core.policy_engine import READONLY_UI_ACTION_TYPES, PolicyEngine
from bc_ai_testing.models.execution import StepResult, StepResultStatus, TestRun
from bc_ai_testing.models.execution import TestRunStatus as RunStatus
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, EvidenceLevel, OperationKind
from bc_ai_testing.models.verification import VerificationReport
from bc_ai_testing.reporting.generator import ReportGenerator
from bc_ai_testing.scenarios.loader import ScenarioLoader
from tests.unit.test_safety_p0 import _gate, _repo, _settings

REPO = Path(__file__).resolve().parents[2]
BASE_URL = "https://businesscentral.dynamics.com/tenant/Sandbox%20Display%20Name?company=TEST%20CO"
JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0" + b"\x00" * 32 + b"\xff\xd9").decode()
BC_TITLE = "Item Card - IT005662 \u00b7 Test item (NEWMKS) - Brave"
BC_WINDOW = guard.WindowInfo(BC_TITLE, "brave.exe", 1)


# ---------------------------------------------------------------- fakes
class FakeTransport:
    """Answers like Freefall 0.2.0's FastMCP tools (one text item per list entry)."""

    def __init__(
        self,
        *,
        modes: list[str] | None = None,
        answers: dict[str, dict[str, Any]] | None = None,
        error: dict[str, str] | None = None,
        hang: set[str] | None = None,
    ) -> None:
        self.modes = list(modes or ["dry-run"])
        self.answers = answers or {}
        self.error = error or {}
        self.hang = hang or set()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.closed = False
        self._seq = 0

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        self.calls.append((name, arguments))
        if name in self.hang:
            await asyncio.sleep(10)
        if name in self.error:
            return ToolResult(texts=[self.error[name]], is_error=True)
        if name == "freefall_observe":
            self._seq += 1
            mode = self.modes.pop(0) if len(self.modes) > 1 else self.modes[0]
            state = {"seq": self._seq, "label": "Listening", "mode": mode, "tasks": []}
            return ToolResult(texts=[json.dumps(state)], images=[("image/jpeg", JPEG_B64)])
        if name == "freefall_decide":
            out = []
            for q in arguments["questions"]:
                answer = dict(self.answers.get(q["name"], {"probability": 0.97}))
                answer.update(name=q["name"], kind=q["kind"], backend="fake")
                out.append(json.dumps(answer))
            return ToolResult(texts=out)
        if name == "freefall_stop":
            return ToolResult(texts=[json.dumps({"stopped": True})])
        raise AssertionError(f"unexpected tool {name}")

    async def aclose(self) -> None:
        self.closed = True

    @property
    def tools(self) -> list[str]:
        return [name for name, _ in self.calls]


def _cu_settings(tmp_path: Path, **overrides: Any):
    base = dict(
        data_dir=tmp_path / "data",
        bc_web_client_url=BASE_URL,
        enable_computer_use=True,
        computer_use_model_egress="local",
    )
    base.update(overrides)
    return _settings(**base)


class Desktop:
    """Fake Win32 desktop. The raiser's return value does not move the foreground."""

    def __init__(self, windows: list[guard.WindowInfo], foreground: guard.WindowInfo) -> None:
        self.windows = list(windows)
        self.foreground = foreground
        self.raised: list[int] = []
        self.raise_result = True

    def read(self) -> guard.WindowInfo:
        return self.foreground

    def listed(self) -> list[guard.WindowInfo]:
        return list(self.windows)

    def raise_hwnd(self, hwnd: int) -> bool:
        self.raised.append(hwnd)
        return self.raise_result


def _bound(settings, transport: FakeTransport, desktop: Desktop, launched=None):
    launched = launched if launched is not None else []
    return FreefallAdapter(
        settings,
        transport_factory=lambda _s: transport,
        window_reader=desktop.read,
        window_lister=desktop.listed,
        window_raiser=desktop.raise_hwnd,
        url_launcher=launched.append,
    )


def _adapter(settings, transport: FakeTransport, *, window=BC_WINDOW, launched=None):
    return _bound(settings, transport, Desktop([window], window), launched)


SCENARIO_ACTIONS = [
    {"type": "cu_open_url", "page": "item_card", "filters": {"No.": "IT005662"}, "wait_ms": 0},
    {
        "type": "cu_window_title",
        "company_marker": "(NEWMKS)",
        "expect_in_title": ["IT005662"],
    },
    {"type": "cu_expect_no_dialog", "name": "no_dialog"},
    {
        "type": "cu_identify_page",
        "name": "page",
        "options": ["Item Card", "Item List"],
        "expected": "Item Card",
    },
    {
        "type": "cu_expect",
        "name": "inventory",
        "field": "Inventory",
        "expected_from": "item.value.0.inventory",
    },
]
NO_DIALOG = {"no_dialog": {"probability": 0.02}}
PAGE_OK = {"page": {"choice": "Item Card", "probabilities": {"Item Card": 0.95, "Item List": 0.05}}}


def _step(
    actions: list[dict[str, Any]], operation: OperationKind = OperationKind.VERIFY
) -> TestPlanStep:
    return TestPlanStep(
        id="cu",
        name="cu",
        adapter=AdapterType.COMPUTER_USE,
        operation=operation,
        evidence_level=EvidenceLevel.UI_WORKFLOW,
        requires_approval=False,
        approved=True,
        params={"actions": actions},
    )


def _context() -> AdapterContext:
    return AdapterContext(
        variables={"item": {"value": [{"number": "IT005662", "inventory": 42.0}]}}
    )


# ---------------------------------------------------------------- client
@pytest.mark.asyncio
async def test_client_parses_observe_and_never_sends_acting_tools() -> None:
    transport = FakeTransport()
    client = FreefallClient(transport)
    obs = await client.observe()
    assert (obs.mode, obs.seq, obs.label) == ("dry-run", 1, "Listening")
    assert obs.acting_mode is False
    for tool in ACTING_TOOLS:
        with pytest.raises(PermissionError):
            await client._call(tool, {})  # noqa: SLF001
    assert transport.tools == ["freefall_observe"]


@pytest.mark.asyncio
async def test_client_decide_reads_structured_and_text_lists() -> None:
    q = Decision(name="a", kind="predicate", instructions="?")

    class Structured(FakeTransport):
        async def call_tool(self, name, arguments):
            return ToolResult(structured={"result": [{"name": "a", "probability": 0.9}]})

    assert (await FreefallClient(Structured()).decide([q]))[0]["probability"] == 0.9

    class Listed(FakeTransport):
        async def call_tool(self, name, arguments):
            return ToolResult(texts=[json.dumps([{"name": "a", "probability": 0.1}])])

    assert (await FreefallClient(Listed()).decide([q]))[0]["probability"] == 0.1

    class Missing(FakeTransport):
        async def call_tool(self, name, arguments):
            return ToolResult(texts=[json.dumps({"name": "other"})])

    with pytest.raises(FreefallError, match="no answer for: a"):
        await FreefallClient(Missing()).decide([q])


@pytest.mark.asyncio
async def test_client_reports_tool_errors_and_bad_frames() -> None:
    client = FreefallClient(FakeTransport(error={"freefall_observe": "no screen frame"}))
    with pytest.raises(FreefallError, match="no screen frame"):
        await client.observe()

    class NoImage(FakeTransport):
        async def call_tool(self, name, arguments):
            return ToolResult(texts=[json.dumps({"mode": "dry-run"})])

    with pytest.raises(FreefallError, match="no state or no image"):
        await FreefallClient(NoImage()).observe()


@pytest.mark.asyncio
async def test_client_timeout_cancels_freefall() -> None:
    transport = FakeTransport(hang={"freefall_decide"})
    client = FreefallClient(transport, timeout_s=0.05)
    with pytest.raises(FreefallError, match="timed out"):
        await client.decide([Decision(name="a", kind="predicate", instructions="?")])
    assert transport.tools == ["freefall_decide", "freefall_stop"]


def test_child_env_is_an_allowlist_and_refuses_safety_overrides_and_cloud_keys() -> None:
    source = {
        "PATH": "C:\\bin",
        "SYSTEMROOT": "C:\\Windows",
        "FREEFALL_CONFIRMATIONS": "false",
        "FREEFALL_DRIVE_ALLOWED": "true",
        "OPENAI_API_KEY": "sk-test",
        "BC_CLIENT_SECRET": "x",
    }
    env = build_child_env([], allow_cloud_keys=False, source=source)
    assert env == {"PATH": "C:\\bin", "SYSTEMROOT": "C:\\Windows"}
    with pytest.raises(FreefallUnavailable, match="safety gate"):
        build_child_env(["FREEFALL_DRIVE_ALLOWED"], allow_cloud_keys=True, source=source)
    for key in CLOUD_KEY_VARS:
        with pytest.raises(FreefallUnavailable, match="cloud model egress"):
            build_child_env([key], allow_cloud_keys=False, source=source)
    assert build_child_env(["OPENAI_API_KEY"], allow_cloud_keys=True, source=source)[
        "OPENAI_API_KEY"
    ]
    assert build_child_env(["FREEFALL_PORT"], allow_cloud_keys=False, source={"FREEFALL_PORT": "1"})


def test_settings_defaults_are_safe_and_lists_parse_from_env(monkeypatch, tmp_path) -> None:
    from bc_ai_testing.config.settings import Settings

    monkeypatch.chdir(tmp_path)  # no .env file
    for name in ("ENABLE_COMPUTER_USE", "COMPUTER_USE_MODEL_EGRESS", "FREEFALL_MCP_COMMAND"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FREEFALL_MCP_ARGS", "mcp,--http")
    monkeypatch.setenv("FREEFALL_ENV_PASSTHROUGH", "FREEFALL_PORT")
    s = Settings()
    assert s.freefall_mcp_args == ["mcp", "--http"]
    assert s.freefall_env_passthrough == ["FREEFALL_PORT"]
    assert s.enable_computer_use is False
    assert s.computer_use_model_egress == "none"
    assert s.freefall_mcp_command == ""


def test_tool_result_reads_mcp_1x_and_2x_and_fails_closed() -> None:
    from types import SimpleNamespace as NS

    from bc_ai_testing.adapters.freefall.client import to_tool_result

    text = NS(type="text", text='{"mode": "dry-run"}')
    v2 = NS(
        content=[text, NS(type="image", mime_type="image/jpeg", data="AA==")],
        is_error=True,
        structured_content={"result": []},
    )
    out = to_tool_result(v2)
    assert out.is_error is True and out.images == [("image/jpeg", "AA==")]
    assert out.structured == {"result": []}
    v1 = NS(
        content=[NS(type="image", mimeType="image/jpeg", data="AA==")],
        isError=False,
        structuredContent=None,
    )
    assert to_tool_result(v1).is_error is False
    assert to_tool_result(NS(content=[text])).is_error is True  # no error flag: fail closed
    with pytest.raises(FreefallError):
        to_tool_result(NS(is_error=False))


def test_stdio_transport_needs_a_configured_command() -> None:
    with pytest.raises(FreefallUnavailable, match="FREEFALL_MCP_COMMAND"):
        StdioTransport("", ["mcp"], {})


# ---------------------------------------------------------------- guard
def test_sandbox_url_is_view_mode_in_the_configured_company(tmp_path) -> None:
    url = guard.sandbox_page_url(_cu_settings(tmp_path), "item_card", {"No.": "IT005662"})
    assert url.startswith(BASE_URL)
    assert "page=30" in url and url.endswith("&mode=view") and "IT005662" in url


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"bc_web_client_url": ""}, "not set"),
        (
            {
                "bc_web_client_url": "https://evil.example/t/Sandbox%20Display%20Name?company=TEST%20CO"
            },
            "must be https",
        ),
        ({"sandbox_environment_ids": []}, "sandbox"),
        ({"allowed_company_ids": []}, "sandbox"),
        (
            {
                "bc_web_client_url": "https://businesscentral.dynamics.com/t/Production?company=TEST%20CO"
            },
            "BC_ENVIRONMENT",
        ),
        (
            {
                "bc_web_client_url": "https://businesscentral.dynamics.com/t/Sandbox%20Display%20Name"
                "?company=OTHER%20CO"
            },
            "refused",
        ),
    ],
)
def test_sandbox_url_fails_closed(tmp_path, overrides, message) -> None:
    with pytest.raises(guard.Blocked, match=message):
        guard.sandbox_page_url(_cu_settings(tmp_path, **overrides), "item_card", {"No.": "X"})


def test_window_check_needs_browser_company_and_expected_text() -> None:
    assert guard.check_window(BC_WINDOW, "(NEWMKS)", ["IT005662"]) == BC_TITLE
    cases = [
        (None, "(NEWMKS)", [], "could not be read"),
        (guard.WindowInfo("Inbox - Outlook", "olk.exe"), "(NEWMKS)", [], "not a browser"),
        (guard.WindowInfo(BC_TITLE, "cursor.exe"), "(NEWMKS)", [], "not a browser"),
        (guard.WindowInfo("Item Card (OTHER) - Brave", "brave.exe"), "(NEWMKS)", [], "company"),
        (BC_WINDOW, "(NEWMKS)", ["IT000001"], "does not show"),
        (BC_WINDOW, "", [], "company_marker"),
    ]
    for window, marker, expect, message in cases:
        with pytest.raises(guard.Blocked, match=message) as caught:
            guard.check_window(window, marker, expect)
        assert "Test item" not in str(caught.value)  # titles never appear in messages


def test_judge_thresholds_and_question_text() -> None:
    assert guard.judge(0.9, 0.85, 0.15) == "pass"
    assert guard.judge(0.1, 0.85, 0.15) == "fail"
    assert guard.judge(0.5, 0.85, 0.15) == "unknown"
    assert guard.judge(None, 0.85, 0.15) == "unknown"
    assert guard.judge(True, 0.85, 0.15) == "unknown"
    q = guard.field_question("n", 'Inv"entory', 42.0)
    assert '"42"' in q.instructions and "Inv'entory" in q.instructions
    assert guard.resolve_path({"a": {"b": [1, {"c": 2}]}}, "a.b.1.c") == 2
    with pytest.raises(ValueError):
        guard.resolve_path({"a": {}}, "a.missing")


# ---------------------------------------------------------------- adapter
@pytest.mark.asyncio
async def test_inventory_matches_api_is_a_ui_pass_with_local_evidence(tmp_path) -> None:
    settings = _cu_settings(tmp_path)
    transport = FakeTransport(answers={**NO_DIALOG, **PAGE_OK, "inventory": {"probability": 0.96}})
    launched: list[str] = []
    result = await _adapter(settings, transport, launched=launched).execute(
        _step(SCENARIO_ACTIONS), _context()
    )
    assert result.success, result.error
    out = result.output
    assert out["verification_source"] == "ui_visual" and out["layer"] == "ui"
    assert [c["outcome"] for c in out["ui_checks"]] == ["pass", "pass"]
    assert out["ui_checks"][1]["expected"] == 42.0 and out["ui_checks"][1]["derived_from_api"]
    assert len(launched) == 1 and "mode=view" in launched[0]
    assert not set(transport.tools) & ACTING_TOOLS
    assert transport.closed
    assert len(result.screenshots) == 1  # one frame, after the hwnd was verified
    for path in result.screenshots:
        assert Path(path).is_file() and Path(path).is_relative_to(settings.data_dir)
    assert all(e["mode"] == "dry-run" and len(e["sha256"]) == 64 for e in out["evidence"])


@pytest.mark.asyncio
async def test_inventory_differs_from_api_is_a_mismatch_with_failure_screenshot(tmp_path) -> None:
    transport = FakeTransport(answers={**NO_DIALOG, **PAGE_OK, "inventory": {"probability": 0.04}})
    result = await _adapter(_cu_settings(tmp_path), transport).execute(
        _step(SCENARIO_ACTIONS), _context()
    )
    assert not result.success
    assert result.error.startswith("UI/API mismatch")
    assert result.output["ui_checks"][-1]["outcome"] == "mismatch"
    assert result.screenshots[-1].endswith("_FAILED.jpg")
    assert "blocked" not in result.output


@pytest.mark.asyncio
async def test_inconclusive_answer_is_ambiguous_never_a_pass(tmp_path) -> None:
    transport = FakeTransport(answers={**NO_DIALOG, **PAGE_OK, "inventory": {"probability": 0.5}})
    result = await _adapter(_cu_settings(tmp_path), transport).execute(
        _step(SCENARIO_ACTIONS), _context()
    )
    assert not result.success and result.output["ambiguous"] is True


@pytest.mark.asyncio
async def test_wrong_page_fails(tmp_path) -> None:
    answers = {**NO_DIALOG, "page": {"choice": "Item List", "probabilities": {"Item List": 0.9}}}
    result = await _adapter(_cu_settings(tmp_path), FakeTransport(answers=answers)).execute(
        _step(SCENARIO_ACTIONS), _context()
    )
    assert not result.success and "Item List" in result.error
    assert "blocked" not in result.output


@pytest.mark.asyncio
@pytest.mark.parametrize("modes", [["background"], ["drive"], ["dry-run", "drive"]])
async def test_acting_mode_blocks_the_step(tmp_path, modes) -> None:
    transport = FakeTransport(modes=modes)
    result = await _adapter(_cu_settings(tmp_path), transport).execute(
        _step(SCENARIO_ACTIONS[1:2] + [{"type": "cu_observe"}]), _context()
    )
    assert result.output["blocked"] is True and "mode" in result.error
    assert "freefall_decide" not in transport.tools
    if modes[0] != "dry-run":
        assert result.screenshots == []


@pytest.mark.asyncio
async def test_unexpected_dialog_blocks_before_any_check(tmp_path) -> None:
    for probability in (0.95, 0.5):  # a dialog, or not sure: both stop
        transport = FakeTransport(answers={"no_dialog": {"probability": probability}})
        result = await _adapter(_cu_settings(tmp_path), transport).execute(
            _step(SCENARIO_ACTIONS[1:3]), _context()
        )
        assert result.output["blocked"] is True and "dialog" in result.error
        assert result.output["ui_checks"] == []


@pytest.mark.asyncio
async def test_wrong_window_blocks(tmp_path) -> None:
    result = await _adapter(
        _cu_settings(tmp_path), FakeTransport(), window=guard.WindowInfo("Inbox", "olk.exe")
    ).execute(_step(SCENARIO_ACTIONS[1:2]), _context())
    assert result.output["blocked"] is True and "not a browser" in result.error


def test_select_and_confirm_use_hwnd_and_title_not_process_alone() -> None:
    other = guard.WindowInfo("Item Card - IT005662 (OTHER) - Brave", "brave.exe", 2)
    wrong_item = guard.WindowInfo("Items (NEWMKS) - Brave", "brave.exe", 3)
    cursor = guard.WindowInfo("bc-ai-testing - Cursor", "Cursor.exe", 9)
    second = guard.WindowInfo(BC_TITLE, "brave.exe", 4)
    expect = ["IT005662"]
    assert guard.select_bc_window([cursor, BC_WINDOW], "(NEWMKS)", expect) == BC_WINDOW
    with pytest.raises(guard.Blocked, match="more than one"):
        guard.select_bc_window([BC_WINDOW, second], "(NEWMKS)", expect)
    with pytest.raises(guard.Blocked, match="company") as company:
        guard.select_bc_window([other], "(NEWMKS)", expect)
    with pytest.raises(guard.Blocked, match="IT005662") as item:
        guard.select_bc_window([wrong_item], "(NEWMKS)", expect)
    with pytest.raises(guard.Blocked, match="not a browser"):
        guard.select_bc_window([cursor], "(NEWMKS)", expect)
    for caught in (company, item):
        assert "Test item" not in str(caught.value)
    assert guard.confirm_foreground(BC_WINDOW, BC_WINDOW, "(NEWMKS)", expect) == BC_WINDOW
    with pytest.raises(guard.Blocked, match="not the verified"):
        guard.confirm_foreground(cursor, BC_WINDOW, "(NEWMKS)", expect)
    renamed = guard.WindowInfo("Items (NEWMKS) - Brave", "brave.exe", BC_WINDOW.hwnd)
    with pytest.raises(guard.Blocked, match="IT005662"):
        guard.confirm_foreground(renamed, BC_WINDOW, "(NEWMKS)", expect)


def _capture_actions(**extra: object) -> list[dict]:
    action = {
        "type": "cu_window_title",
        "company_marker": "(NEWMKS)",
        "expect_in_title": ["IT005662"],
        "wait_ms": 0,
        "bring_to_front": True,
    }
    action.update(extra)
    return [action, {"type": "cu_observe", "name": "final_evidence"}]


async def _refused(tmp_path, desktop: Desktop, transport: FakeTransport | None = None):
    transport = transport or FakeTransport()
    result = await _bound(_cu_settings(tmp_path), transport, desktop).execute(
        _step(_capture_actions()), _context()
    )
    assert result.output["blocked"] is True
    assert result.screenshots == []
    folder = tmp_path / "data" / "screenshots" / "freefall"
    assert not folder.exists() or list(folder.glob("*.jpg")) == []
    return result, transport


@pytest.mark.asyncio
async def test_cursor_foreground_is_blocked_and_not_saved(tmp_path) -> None:
    cursor = guard.WindowInfo("bc-ai-testing - Cursor", "Cursor.exe", 9)
    desktop = Desktop([BC_WINDOW, cursor], cursor)
    result, transport = await _refused(tmp_path, desktop)
    assert "not the verified" in result.error
    assert desktop.raised == [BC_WINDOW.hwnd]  # asked Windows; did not trust the answer
    assert "freefall_observe" not in transport.tools
    assert "Cursor" not in result.error and "Test item" not in result.error


@pytest.mark.asyncio
async def test_multiple_brave_windows_are_not_guessed(tmp_path) -> None:
    other = guard.WindowInfo(BC_TITLE, "msedge.exe", 8)
    desktop = Desktop([BC_WINDOW, other], BC_WINDOW)
    result, transport = await _refused(tmp_path, desktop)
    assert "more than one" in result.error
    assert desktop.raised == []
    assert "freefall_observe" not in transport.tools


@pytest.mark.asyncio
async def test_wrong_company_marker_blocks_before_capture(tmp_path) -> None:
    window = guard.WindowInfo("Item Card - IT005662 (OTHER) - Brave", "brave.exe", 2)
    result, transport = await _refused(tmp_path, Desktop([window], window))
    assert "company" in result.error and "(NEWMKS)" in result.error
    assert "freefall_observe" not in transport.tools


@pytest.mark.asyncio
async def test_wrong_item_number_blocks_before_capture(tmp_path) -> None:
    window = guard.WindowInfo("Items (NEWMKS) - Brave", "brave.exe", 3)
    result, transport = await _refused(tmp_path, Desktop([window], window))
    assert "IT005662" in result.error
    assert "freefall_observe" not in transport.tools


@pytest.mark.asyncio
async def test_foreground_operation_failing_is_not_treated_as_success(tmp_path) -> None:
    """SetForegroundWindow can return true while Cursor stays in front."""
    cursor = guard.WindowInfo("bc-ai-testing - Cursor", "Cursor.exe", 9)
    desktop = Desktop([BC_WINDOW], cursor)
    desktop.raise_result = True
    result, transport = await _refused(tmp_path, desktop)
    assert "not the verified" in result.error
    assert desktop.raised == [BC_WINDOW.hwnd]
    assert "freefall_observe" not in transport.tools


@pytest.mark.asyncio
async def test_window_change_between_validation_and_capture_discards_the_frame(tmp_path) -> None:
    cursor = guard.WindowInfo("bc-ai-testing - Cursor", "Cursor.exe", 9)
    desktop = Desktop([BC_WINDOW], BC_WINDOW)

    class Flip(FakeTransport):
        async def call_tool(self, name: str, arguments: dict) -> ToolResult:
            if name == "freefall_observe":
                desktop.foreground = cursor
            return await super().call_tool(name, arguments)

    transport = Flip()
    result = await _bound(_cu_settings(tmp_path), transport, desktop).execute(
        _step(_capture_actions()), _context()
    )
    assert result.output["blocked"] is True and "changed before the screenshot" in result.error
    assert result.screenshots == []
    folder = tmp_path / "data" / "screenshots" / "freefall"
    assert not folder.exists() or list(folder.glob("*.jpg")) == []
    assert transport.tools == ["freefall_observe"]  # taken, then rejected, not saved


@pytest.mark.asyncio
async def test_verified_hwnd_is_captured_when_title_and_foreground_match(tmp_path) -> None:
    desktop = Desktop([BC_WINDOW], BC_WINDOW)
    transport = FakeTransport()
    result = await _bound(_cu_settings(tmp_path), transport, desktop).execute(
        _step(_capture_actions()), _context()
    )
    assert result.success, result.error
    assert result.output["action_results"][0]["hwnd"] == BC_WINDOW.hwnd
    assert len(result.screenshots) == 1
    assert Path(result.screenshots[0]).is_file()


@pytest.mark.asyncio
async def test_window_title_does_not_raise_unless_asked(tmp_path) -> None:
    cursor = guard.WindowInfo("Cursor", "cursor.exe", 9)
    desktop = Desktop([BC_WINDOW], cursor)
    action = _capture_actions(bring_to_front=False)[0]
    result = await _bound(_cu_settings(tmp_path), FakeTransport(), desktop).execute(
        _step([action]), _context()
    )
    assert result.output["blocked"] is True
    assert desktop.raised == []


@pytest.mark.asyncio
async def test_model_egress_none_blocks_model_questions_before_freefall_starts(tmp_path) -> None:
    started = []
    adapter = FreefallAdapter(
        _cu_settings(tmp_path, computer_use_model_egress="none"),
        transport_factory=lambda s: started.append(s) or FakeTransport(),
    )
    result = await adapter.execute(_step(SCENARIO_ACTIONS), _context())
    assert result.output["blocked"] is True and "COMPUTER_USE_MODEL_EGRESS" in result.error
    assert started == []


@pytest.mark.asyncio
async def test_egress_none_still_allows_observe_only(tmp_path) -> None:
    transport = FakeTransport()
    result = await _adapter(
        _cu_settings(tmp_path, computer_use_model_egress="none"), transport
    ).execute(_step(_capture_actions(bring_to_front=False)), _context())
    assert result.success, result.error
    assert transport.tools == ["freefall_observe"] * 2  # evidence, then the closing mode check


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "step",
    [
        _step([{"type": "cu_observe"}], operation=OperationKind.UPDATE),
        _step([{"type": "cu_observe"}], operation=OperationKind.UI_ACTION),
        _step([{"type": "cu_observe"}], operation=OperationKind.POST),
        _step([{"type": "cu_act", "lines": ["click 1 1"]}]),
        _step([{"type": "click", "selector": "x"}]),
        _step([{"type": "cu_open_url", "url": "https://businesscentral.dynamics.com/x"}]),
        _step([]),
    ],
)
async def test_anything_that_could_act_is_blocked_before_freefall_starts(tmp_path, step) -> None:
    started = []
    adapter = FreefallAdapter(
        _cu_settings(tmp_path), transport_factory=lambda s: started.append(s) or FakeTransport()
    )
    result = await adapter.execute(step, _context())
    assert result.output["blocked"] is True and not result.success
    assert started == []


@pytest.mark.asyncio
async def test_disabled_engine_blocks(tmp_path) -> None:
    result = await _adapter(
        _cu_settings(tmp_path, enable_computer_use=False), FakeTransport()
    ).execute(_step([{"type": "cu_observe"}]), _context())
    assert result.output["blocked"] is True and "ENABLE_COMPUTER_USE" in result.error


@pytest.mark.asyncio
async def test_freefall_not_configured_is_blocked(tmp_path) -> None:
    adapter = FreefallAdapter(
        _cu_settings(tmp_path, freefall_mcp_command="")
    )  # real default transport
    result = await adapter.execute(_step([{"type": "cu_observe"}]), _context())
    assert result.output["blocked"] is True and "FREEFALL_MCP_COMMAND" in result.error


# ---------------------------------------------------------------- policy and engine
def test_policy_lists_exactly_the_adapter_readonly_actions() -> None:
    in_policy = {t for t in READONLY_UI_ACTION_TYPES if t.startswith("cu_")}
    assert in_policy == set(CU_READONLY_ACTIONS)
    policy = PolicyEngine(_settings())
    params = {"actions": [{"type": t} for t in sorted(CU_READONLY_ACTIONS)]}
    assert policy.step_is_mutating(OperationKind.UI_ACTION, params) is False
    params["actions"].append({"type": "cu_act"})
    assert policy.step_is_mutating(OperationKind.UI_ACTION, params) is True


def test_computer_use_engine_is_off_by_default_and_built_when_enabled(tmp_path) -> None:
    settings = _settings(data_dir=tmp_path / "data")
    gate, approvals = _gate(settings, _repo(tmp_path))
    assert settings.computer_use_model_egress == "none"
    assert (
        "computer_use"
        not in ExecutionEngine(approvals, safety_gate=gate, settings=settings)._engines
    )  # noqa: SLF001

    enabled = _cu_settings(tmp_path / "on")
    gate2, approvals2 = _gate(enabled, _repo(tmp_path / "on"))
    engines = ExecutionEngine(approvals2, safety_gate=gate2, settings=enabled)._engines  # noqa: SLF001
    assert isinstance(engines["computer_use"], FreefallAdapter)


class _ItemApi(BaseAdapter):
    adapter_type = AdapterType.BC_API

    async def execute(self, step, context) -> AdapterResult:
        output = {"value": [{"number": "IT005662", "inventory": 42}]}
        context.variables["item"] = output
        return AdapterResult(success=True, output=output)


def _plan(cu_actions) -> TestPlan:
    api = TestPlanStep(
        id="api",
        name="api",
        adapter=AdapterType.BC_API,
        operation=OperationKind.QUERY,
        requires_approval=False,
        approved=True,
        order=0,
    )
    cu = _step(cu_actions)
    cu.order = 1
    return TestPlan(title="C", objective="o", natural_language_request="r", steps=[api, cu])


async def _run(tmp_path, transport, actions):
    settings = _cu_settings(tmp_path)
    gate, approvals = _gate(settings, _repo(tmp_path))
    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={
            AdapterType.BC_API: _ItemApi(),
            AdapterType.COMPUTER_USE: _adapter(settings, transport),
        },
    )
    plan = _plan(actions)
    return plan, await engine.execute(plan)


@pytest.mark.asyncio
async def test_engine_runs_scenario_c_shape_to_api_pass_and_ui_pass(tmp_path) -> None:
    transport = FakeTransport(answers={**NO_DIALOG, **PAGE_OK, "inventory": {"probability": 0.97}})
    plan, result = await _run(tmp_path, transport, SCENARIO_ACTIONS)
    assert result.status == RunStatus.PASSED
    assert result.steps[1].business_verification == "absent"  # a UI pass is not a business pass
    verdict = hybrid_verdict(plan.steps, result.steps)
    assert verdict["labels"] == ["UI PASS", "API PASS"]


@pytest.mark.asyncio
async def test_engine_reports_mismatch_and_blocked(tmp_path) -> None:
    transport = FakeTransport(answers={**NO_DIALOG, **PAGE_OK, "inventory": {"probability": 0.02}})
    plan, result = await _run(tmp_path / "m", transport, SCENARIO_ACTIONS)
    assert result.status == RunStatus.FAILED
    assert hybrid_verdict(plan.steps, result.steps)["labels"] == ["UI/API MISMATCH", "API PASS"]

    plan, result = await _run(tmp_path / "b", FakeTransport(modes=["background"]), SCENARIO_ACTIONS)
    assert result.status == RunStatus.BLOCKED
    assert result.steps[1].status == StepResultStatus.BLOCKED
    assert hybrid_verdict(plan.steps, result.steps)["labels"] == ["BLOCKED", "API PASS"]


# ---------------------------------------------------------------- hybrid verdict
def _result(step_id: str, status: StepResultStatus, output: dict | None = None) -> StepResult:
    return StepResult(step_id=step_id, name=step_id, status=status, output=output or {})


def _plain(step_id: str, adapter: AdapterType, engine: str | None = None) -> TestPlanStep:
    return TestPlanStep(
        id=step_id, name=step_id, adapter=adapter, operation=OperationKind.VERIFY, engine_id=engine
    )


def test_hybrid_verdict_labels() -> None:
    steps = [
        _plain("ui", AdapterType.COMPUTER_USE),
        _plain("api", AdapterType.BC_API),
        _plain("al", AdapterType.AL_TEST),
    ]
    value_ok = {"ui_checks": [{"kind": "value", "outcome": "pass", "derived_from_api": True}]}
    passed = [
        _result(s.id, StepResultStatus.PASSED, value_ok if s.id == "ui" else None) for s in steps
    ]
    v = hybrid_verdict(steps, passed)
    assert (
        v["labels"] == ["UI PASS", "API PASS", "AL TEST PASS"] and v["all_declared_layers_passed"]
    )

    v = hybrid_verdict(steps, passed[:2])  # AL declared but never ran
    assert v["labels"][-1] == "AL TEST NOT RUN" and not v["all_declared_layers_passed"]

    failed_ui = _result("ui", StepResultStatus.FAILED, {"ui_checks": [{"outcome": "fail"}]})
    assert hybrid_verdict(steps, [failed_ui, *passed[1:]])["labels"][0] == "FAILED"
    unknown = _result("ui", StepResultStatus.UNKNOWN)
    assert hybrid_verdict(steps, [unknown, *passed[1:]])["labels"][0] == "UI UNKNOWN"
    captured = _result("ui", StepResultStatus.PASSED, {"ui_checks": []})
    v = hybrid_verdict(steps, [captured, *passed[1:]])
    assert v["labels"][0] == "UI CAPTURED (value not verified)"
    assert v["layers"]["ui"] == "captured" and not v["all_declared_layers_passed"]
    page_only = _result(
        "ui", StepResultStatus.PASSED, {"ui_checks": [{"kind": "page", "outcome": "pass"}]}
    )
    assert hybrid_verdict(steps, [page_only, *passed[1:]])["layers"]["ui"] == "captured"
    blocked_api = _result("api", StepResultStatus.BLOCKED)
    v = hybrid_verdict(steps, [passed[0], blocked_api, passed[2]])
    assert v["labels"] == ["UI PASS", "BLOCKED", "AL TEST PASS"] and v["overall"] == "blocked"

    # Engine routing wins over the declared adapter; playwright is the UI layer too.
    routed = [
        _plain("r", AdapterType.BC_API, engine="al_runner"),
        _plain("p", AdapterType.PLAYWRIGHT),
    ]
    v = hybrid_verdict(
        routed, [_result("r", StepResultStatus.PASSED), _result("p", StepResultStatus.PASSED)]
    )
    assert v["layers"] == {"al": "pass", "ui": "pass"}
    assert hybrid_verdict([], [])["labels"] == []


def test_report_shows_verification_layers(tmp_path) -> None:
    steps = [_plain("ui", AdapterType.COMPUTER_USE), _plain("api", AdapterType.BC_API)]
    plan = TestPlan(title="C", objective="o", natural_language_request="r", steps=steps)
    run = TestRun(
        plan_id=plan.id,
        title="C",
        step_results=[
            _result(
                "ui",
                StepResultStatus.FAILED,
                {"ui_checks": [{"outcome": "mismatch", "derived_from_api": True}]},
            ),
            _result("api", StepResultStatus.PASSED),
        ],
    )
    md, js = ReportGenerator(tmp_path).generate(
        plan, run, VerificationReport(plan_id=plan.id, run_id=run.id)
    )
    text = Path(md).read_text(encoding="utf-8")
    assert "## Verification Layers" in text and "`UI/API MISMATCH`" in text
    assert (
        json.loads(Path(js).read_text(encoding="utf-8"))["hybrid_verdict"]["overall"] == "mismatch"
    )


# ---------------------------------------------------------------- scenario C
def test_scenario_c_loads_and_is_read_only() -> None:
    scenario = ScenarioLoader().load_file(
        REPO / "scenarios" / "inventory" / "item_visual_vs_api.yaml"
    )
    policy = PolicyEngine(_settings())
    assert [s.adapter for s in scenario.steps] == [AdapterType.BC_API, AdapterType.COMPUTER_USE]
    for step in scenario.steps:
        assert policy.step_is_mutating(step.operation, step.params) is False
    actions = scenario.steps[1].params["actions"]
    assert {a["type"] for a in actions} <= CU_READONLY_ACTIONS
    assert all("url" not in a for a in actions)
    title = next(a for a in actions if a["type"] == "cu_window_title")
    assert title["company_marker"] == "(NEWMKS)"
    assert "IT005662" in title["expect_in_title"]
    assert title["bring_to_front"] is True


def test_delivery_batch_visual_scenario_is_read_only_and_does_not_invent_batch_values() -> None:
    scenario = ScenarioLoader().load_file(
        REPO / "scenarios" / "purchase" / "delivery_batch_visual_verification.yaml"
    )
    policy = PolicyEngine(_settings())
    assert [s.adapter for s in scenario.steps] == [AdapterType.BC_API, AdapterType.COMPUTER_USE]
    api, visual = scenario.steps
    assert policy.step_is_mutating(api.operation, api.params) is False
    assert policy.step_is_mutating(visual.operation, visual.params) is False
    assert api.params["path"] == "purchaseOrders"
    assert "26KPO0491" in api.params["query"]["$filter"]
    actions = visual.params["actions"]
    assert {a["type"] for a in actions} <= CU_READONLY_ACTIONS
    assert all("url" not in a for a in actions)
    assert not any(a["type"] in {"cu_expect", "cu_read_value", "cu_identify_page"} for a in actions)
    titles = [a for a in actions if a["type"] == "cu_window_title"]
    assert len(titles) == 2
    assert all(
        a["company_marker"] == "(NEWMKS)" and "26KPO0491" in a["expect_in_title"] for a in titles
    )
    assert [a["page"] for a in actions if a["type"] == "cu_open_url"] == [
        "purchase_order",
        "delivery_batches",
    ]
