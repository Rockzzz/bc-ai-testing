"""BC web client kit: URLs, page registry, JS helper, bc_* actions, policy, adapter wiring."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from bc_ai_testing.adapters.base import AdapterContext
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.bc_ui import actions as bc_actions
from bc_ai_testing.bc_ui.actions import (
    BC_MUTATING_ACTIONS,
    BC_READONLY_ACTIONS,
    check_fields,
    check_grid,
    posting_actions,
    run_bc_action,
    values_match,
)
from bc_ai_testing.bc_ui.auth import record_state_key, state_path, usable_state
from bc_ai_testing.bc_ui.client import BCUIError
from bc_ai_testing.bc_ui.js import helpers_js, helpers_js_min
from bc_ai_testing.bc_ui.registry import pages, resolve_page
from bc_ai_testing.bc_ui.urls import bc_filter, page_url
from bc_ai_testing.core.policy_engine import READONLY_UI_ACTION_TYPES, PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, OperationKind
from bc_ai_testing.scenarios.loader import ScenarioLoader
from tests.unit.test_safety_p0 import _settings

BASE = "https://businesscentral.dynamics.com/tenant/SANDBOX?company=TEST%20CO"
REPO = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- URLs and registry
def test_bc_filter_quotes_and_joins() -> None:
    assert bc_filter({"No.": "26KPO0505"}) == "'No.' IS '26KPO0505'"
    assert bc_filter({"Document No.": "X", "Batch No.": 1}) == (
        "'Document No.' IS 'X' AND 'Batch No.' IS '1'"
    )
    assert bc_filter({"Name": "O'Brien"}) == "'Name' IS 'O''Brien'"


def test_page_url_encodes_filter() -> None:
    url = page_url(BASE, 50, {"No.": "26KPO0505"})
    assert url == BASE + "&page=50&filter=%27No.%27%20IS%20%2726KPO0505%27"
    assert page_url("https://x/t/env", "9307") == "https://x/t/env?page=9307"
    assert page_url(BASE, 50, mode="view").endswith("&page=50&mode=view")


@pytest.mark.parametrize("bad", ["", "abc"])
def test_page_url_rejects_bad_input(bad: str) -> None:
    with pytest.raises(ValueError):
        page_url(BASE if bad else "", bad or 50)


def test_page_registry_aliases() -> None:
    assert resolve_page("purchase_order") == 50
    assert resolve_page("payment_stages") == 70743
    assert resolve_page("70724") == 70724
    assert resolve_page(256) == 256
    with pytest.raises(ValueError, match="unknown BC page alias"):
        resolve_page("no_such_page")
    assert all("id" in entry for entry in pages().values())


# ---------------------------------------------------------------- JS helper
def test_js_helper_exports_api() -> None:
    src = helpers_js()
    for name in (
        "page",
        "grid",
        "grids",
        "field",
        "fields",
        "dialogs",
        "errors",
        "actions",
        "cell",
        "cellPoint",
        "markCell",
        "markField",
        "clearMarks",
    ):
        assert f"    {name}," in src, name
    mini = helpers_js_min()
    assert "window.__bc" in mini and "/*" not in mini
    assert len(mini) < len(src)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("variant", ["full", "min"])
def test_js_helper_parses(variant: str) -> None:
    code = helpers_js() if variant == "full" else helpers_js_min()
    proc = subprocess.run(
        ["node", "-e", "new Function(require('fs').readFileSync(0, 'utf8'))"],
        input=code,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


# ---------------------------------------------------------------- policy
def test_readonly_bc_actions_match_policy_allowlist() -> None:
    bc_in_policy = {t for t in READONLY_UI_ACTION_TYPES if t.startswith("bc_")}
    assert bc_in_policy == set(BC_READONLY_ACTIONS)
    assert not (BC_MUTATING_ACTIONS & READONLY_UI_ACTION_TYPES)


def test_policy_classifies_bc_steps() -> None:
    policy = PolicyEngine(_settings())
    reads = {
        "actions": [
            {"type": "bc_open", "page": 50},
            {"type": "bc_read_grid"},
            {"type": "bc_screenshot"},
        ]
    }
    assert policy.step_is_mutating(OperationKind.UI_ACTION, reads) is False
    for kind in BC_MUTATING_ACTIONS:
        params = {"actions": [{"type": "bc_open", "page": 50}, {"type": kind}]}
        assert policy.step_is_mutating(OperationKind.UI_ACTION, params) is True, kind


def test_posting_actions_detected() -> None:
    acts = [
        {"type": "bc_action", "name": "Post..."},
        {"type": "bc_dialog", "button": "OK", "choose": "Receive and Invoice"},
        {"type": "bc_action", "name": "Post", "menu": ["Posting"]},
        {"type": "bc_action", "name": "Release"},
        {"type": "bc_action", "name": "Send to Payment Journal"},
        {"type": "bc_read_grid"},
    ]
    assert posting_actions(acts) == ["Post...", "Receive and Invoice", "Post", "Posting"]
    assert posting_actions([{"type": "bc_action", "name": "Reopen"}]) == []


# ---------------------------------------------------------------- expectations
def test_values_match_numbers_and_text() -> None:
    assert values_match("18,854.99", 18854.99)
    assert values_match("0.00", 0)
    assert values_match("-3,738.13", "-3738.13")
    assert values_match("Fully Paid", "fully paid")
    assert not values_match("8,924.37", 8924.36)
    assert not values_match("Batch 1", "Batch 2")


def test_check_grid_and_fields() -> None:
    rows = [
        {"Batch No.": "1", "Status": "Partially Paid", "Outstanding": "8,924.37"},
        {"Batch No.": "2", "Status": "Fully Paid", "Outstanding": "0.00"},
    ]
    ok = [{"where": {"Batch No.": 2}, "values": {"Status": "Fully Paid", "Outstanding": 0}}]
    assert check_grid(rows, ok) == []
    bad = check_grid(
        rows,
        [
            {"where": {"Batch No.": 1}, "values": {"Status": "Fully Paid"}},
            {"where": {"Batch No.": 3}},
            {"where": {}, "count": 3},
        ],
    )
    assert len(bad) == 3 and "expected 'Fully Paid'" in bad[0]
    assert check_fields({"Status": "Released"}, {"Status": "Released"}) == []
    assert check_fields({"Status": "Open"}, {"Status": "Released", "Missing": 1})


class FakeBC:
    """Stands in for BCPage; records calls."""

    def __init__(self, page_errors: list[str] | None = None) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.page_errors = page_errors or []

    async def open(self, page: int, filters: Any) -> dict[str, Any]:
        self.calls.append(("open", (page, filters)))
        return {"title": "Purchase Order", "grids": ["Lines (3)"]}

    async def read_grid(self, *args: Any) -> dict[str, Any]:
        self.calls.append(("read_grid", args))
        return {"rows": [{"Batch No.": "1", "Status": "Fully Paid"}]}

    async def read_fields(self, names: list[str]) -> dict[str, Any]:
        return {n: "Released" for n in names}

    async def set_cell(self, *args: Any) -> dict[str, Any]:
        self.calls.append(("set_cell", args))
        return {"before": "17.50", "after": "20.00", "page": {"errors": self.page_errors}}

    async def click_action(self, name: str, menu: list[str]) -> dict[str, Any]:
        self.calls.append(("click_action", (name, menu)))
        return {"dialogs": [], "errors": self.page_errors}

    async def dialogs(self) -> list[dict[str, Any]]:
        self.dialog_polls = getattr(self, "dialog_polls", 0) + 1
        if self.dialog_polls < getattr(self, "dialog_after", 1):
            return []  # dialog not open yet
        return [{"text": "Do you want to post the journal lines?"}]

    async def expand(self, caption: str) -> bool:
        self.calls.append(("expand", (caption,)))
        return True

    async def select_row(self, *args: Any) -> dict[str, Any]:
        self.calls.append(("select_row", args))
        return {"row": f"{args[1]}={args[2]}"}

    async def screenshot(self, path: Path, *, full_page: bool = False) -> str:
        return str(path)


async def _run(bc: FakeBC, action: dict[str, Any], saved: dict[str, Any] | None = None) -> Any:
    return await run_bc_action(
        bc, action, screenshot_dir=Path("shots"), step_id="s", index=1, saved=saved
    )


@pytest.mark.asyncio
async def test_run_bc_action_read_and_expect() -> None:
    bc = FakeBC()
    res = await _run(bc, {"type": "bc_open", "page": "purchase_order", "filter": {"No.": "X"}})
    assert bc.calls[0] == ("open", (50, {"No.": "X"}))
    assert res["grids"] == ["Lines (3)"]

    saved: dict[str, Any] = {}
    action = {
        "type": "bc_read_grid",
        "save_as": "stages",
        "expect": [{"where": {"Batch No.": 1}, "values": {"Status": "Fully Paid"}}],
    }
    await _run(bc, action, saved)
    assert saved["stages"]["rows"][0]["Status"] == "Fully Paid"

    with pytest.raises(AssertionError, match="expected 'Partially Paid'"):
        await _run(
            bc,
            {
                "type": "bc_read_grid",
                "expect": [{"where": {"Batch No.": 1}, "values": {"Status": "Partially Paid"}}],
            },
        )
    with pytest.raises(AssertionError):
        await _run(
            bc, {"type": "bc_read_fields", "fields": ["Status"], "expect": {"Status": "Open"}}
        )
    await _run(bc, {"type": "bc_expect_dialog", "contains": "post the journal"})
    shot = await _run(bc, {"type": "bc_screenshot", "name": "stages after/increase"})
    assert shot["screenshot"].endswith("s_01_stages-after-increase.png")


@pytest.mark.asyncio
async def test_run_bc_action_mutations() -> None:
    bc = FakeBC()
    res = await _run(
        bc,
        {
            "type": "bc_set_cell",
            "grid": "Lines",
            "key": {"Line No.": 20000},
            "column": "Direct Unit Cost Excl. VAT",
            "value": 20,
        },
    )
    assert bc.calls[-1] == (
        "set_cell",
        ("Lines", "Line No.", 20000, "Direct Unit Cost Excl. VAT", 20),
    )
    assert res["after"] == "20.00"
    with pytest.raises(ValueError, match="exactly one column"):
        await _run(bc, {"type": "bc_set_cell", "key": {"a": 1, "b": 2}, "column": "c", "value": 1})
    with pytest.raises(ValueError, match="unknown bc action"):
        await _run(bc, {"type": "bc_fly"})


@pytest.mark.asyncio
async def test_bc_error_after_change_stops_the_step() -> None:
    bc = FakeBC(page_errors=["Status must be equal to 'Open'"])
    with pytest.raises(BCUIError, match="Status must be equal"):
        await _run(bc, {"type": "bc_action", "name": "Release"})
    res = await _run(bc, {"type": "bc_action", "name": "Release", "allow_errors": True})
    assert res["errors"]


# ---------------------------------------------------------------- auth state
def test_auth_state_only_loads_for_same_environment(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path, bc_web_client_url=BASE)
    assert usable_state(settings) is None
    path = state_path(settings)
    path.parent.mkdir(parents=True)
    path.write_text("{}", "utf-8")
    assert usable_state(settings) is None  # no key file yet
    record_state_key(settings, path)
    assert usable_state(settings) == path
    other = _settings(data_dir=tmp_path, bc_web_client_url=BASE, bc_environment_id="other-env")
    assert state_path(other) != path
    assert usable_state(other) is None
    (path.with_suffix(".key.json")).write_text(json.dumps({"tenant_id": "x"}), "utf-8")
    assert usable_state(settings) is None


# ---------------------------------------------------------------- scenario + adapter
def test_example_scenario_loads_and_classifies() -> None:
    scenario = ScenarioLoader().load_file(
        REPO / "scenarios/purchase/delivery_batch_adv100_value_change.yaml"
    )
    policy = PolicyEngine(_settings())
    kinds = {s.id: policy.step_is_mutating(s.operation, s.params) for s in scenario.steps}
    assert kinds == {"inspect_baseline": False, "increase_price": True, "restore_price": True}
    for step in scenario.steps:
        for action in step.params["actions"]:
            assert action["type"] in bc_actions.BC_ACTIONS
        assert posting_actions(step.params["actions"]) == []


def _step(actions: list[dict[str, Any]]) -> tuple[TestPlanStep, AdapterContext]:
    step = TestPlanStep(
        id="ui",
        name="bc",
        adapter=AdapterType.PLAYWRIGHT,
        operation=OperationKind.UI_ACTION,
        requires_approval=False,
        params={"actions": actions},
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    return step, AdapterContext(plan=plan)


@pytest.mark.asyncio
async def test_adapter_refuses_posting_without_switch(tmp_path: Path) -> None:
    settings = _settings(data_dir=tmp_path, bc_web_client_url=BASE, test_allow_posting=False)
    adapter = PlaywrightAdapter(settings=settings, safety_gate=SafetyGate(settings=settings))
    step, ctx = _step([{"type": "bc_action", "name": "Post..."}])
    result = await adapter.execute(step, ctx)
    assert result.success is False
    assert "TEST_ALLOW_POSTING" in (result.error or "")


@pytest.mark.asyncio
async def test_adapter_runs_readonly_bc_actions(tmp_path: Path, monkeypatch) -> None:
    pages_opened: list[dict[str, Any]] = []
    init_scripts: list[str] = []

    class FakePage:
        url = BASE

        async def add_init_script(self, script: str) -> None:
            init_scripts.append(script)

        async def goto(self, url: str, wait_until: str = "domcontentloaded") -> None:
            self.url = url

        async def screenshot(self, path: str, full_page: bool = False) -> None:
            return None

    class FakeBrowser:
        async def new_page(self, **kwargs: Any) -> FakePage:
            pages_opened.append(kwargs)
            return FakePage()

        async def close(self) -> None:
            return None

    class FakePlaywright:
        class chromium:  # noqa: N801 - mimics the Playwright attribute
            @staticmethod
            async def launch(**kwargs: Any) -> FakeBrowser:
                return FakeBrowser()

        async def __aenter__(self) -> FakePlaywright:
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

    module = types.ModuleType("playwright.async_api")
    module.async_playwright = lambda: FakePlaywright()  # type: ignore[attr-defined]
    package = types.ModuleType("playwright")
    package.async_api = module  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", package)
    monkeypatch.setitem(sys.modules, "playwright.async_api", module)

    seen: list[str] = []

    async def fake_run(bc: Any, action: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        seen.append(action["type"])
        if action.get("fail"):
            raise AssertionError("Status: expected 'Fully Paid', got 'Pending'")
        kwargs["saved"]["x"] = {"rows": []}
        return {"type": action["type"]}

    monkeypatch.setattr(bc_actions, "run_bc_action", fake_run)
    settings = _settings(data_dir=tmp_path, bc_web_client_url=BASE)
    adapter = PlaywrightAdapter(settings=settings, safety_gate=SafetyGate(settings=settings))

    step, ctx = _step([{"type": "bc_open", "page": 50}, {"type": "bc_read_grid"}])
    result = await adapter.execute(step, ctx)
    assert result.success is True, result.error
    assert seen == ["bc_open", "bc_read_grid"]
    assert init_scripts and "window.__bc" in init_scripts[0]
    assert pages_opened[0] == {"viewport": {"width": 1440, "height": 900}}  # no auth state saved
    assert result.output["saved"] == {"x": {"rows": []}}

    step, ctx = _step([{"type": "bc_read_grid", "fail": True}, {"type": "bc_screenshot"}])
    result = await adapter.execute(step, ctx)
    assert result.success is False
    assert "expected 'Fully Paid'" in (result.error or "")
    assert any(s.endswith("ui_00_FAILED.png") for s in result.screenshots)


# ---------------------------------------------------------------- ui run (read-only runner)
@pytest.mark.asyncio
async def test_ui_run_executes_only_readonly_steps(tmp_path: Path, monkeypatch, capsys) -> None:
    from bc_ai_testing.bc_ui import cli as ui_cli

    settings = _settings(data_dir=tmp_path, bc_web_client_url=BASE)
    assert (
        await ui_cli._run_readonly(settings, "purchase.delivery_batch.adv100_value_change", []) == 2
    )  # no sign-in saved yet
    path = state_path(settings)
    path.parent.mkdir(parents=True)
    path.write_text("{}", "utf-8")
    record_state_key(settings, path)

    ran: list[str] = []

    async def fake_execute(self: Any, step: Any, context: Any) -> Any:
        from bc_ai_testing.adapters.base import AdapterResult

        ran.append(step.id)
        return AdapterResult(
            success=True,
            output={
                "action_results": [{"type": "bc_open", "ok": True, "duration_ms": 5, "title": "PO"}]
            },
        )

    monkeypatch.setattr(PlaywrightAdapter, "execute", fake_execute)
    monkeypatch.chdir(REPO)
    code = await ui_cli._run_readonly(settings, "purchase.delivery_batch.adv100_value_change", [])
    out = capsys.readouterr().out
    assert code == 0
    assert ran == ["inspect_baseline"]
    assert "increase_price: NOT RUN (changes data" in out
    assert "restore_price: NOT RUN" in out
    folder = tmp_path / "reports" / "scenario-runs"
    report = json.loads(next(folder.glob("*.json")).read_text("utf-8"))
    by_id = {step["id"]: step["status"] for step in report["steps"]}
    assert by_id["inspect_baseline"] == "PASS"
    assert by_id["increase_price"] == "NOT RUN"
    assert by_id["restore_price"] == "NOT RUN"
    assert report["result"] == "INCOMPLETE"
    assert "PASS" not in {by_id["increase_price"], by_id["restore_price"]}


@pytest.mark.asyncio
async def test_expand_and_select_row_actions() -> None:
    bc = FakeBC()
    res = await _run(bc, {"type": "bc_expand", "section": "Batch Lines"})
    assert res["expanded"] is True and bc.calls[-1] == ("expand", ("Batch Lines",))
    res = await _run(
        bc, {"type": "bc_select_row", "grid": "Batch Lines", "key": {"Line No.": 100000}}
    )
    assert bc.calls[-1] == ("select_row", ("Batch Lines", "Line No.", 100000))
    assert res["row"] == "Line No.=100000"
    policy = PolicyEngine(_settings())
    params = {
        "actions": [
            {"type": "bc_open", "page": 70724},
            {"type": "bc_expand"},
            {"type": "bc_select_row"},
        ]
    }
    assert policy.step_is_mutating(OperationKind.UI_ACTION, params) is False


@pytest.mark.asyncio
async def test_expect_dialog_waits_for_dialog_to_open() -> None:
    bc = FakeBC()
    bc.dialog_after = 3  # dialog shows on the third poll
    res = await _run(bc, {"type": "bc_expect_dialog", "contains": "post the journal"})
    assert "post the journal" in res["dialog"] and bc.dialog_polls == 3
    late = FakeBC()
    late.dialog_after = 10_000
    with pytest.raises(AssertionError, match="expected a dialog"):
        await _run(late, {"type": "bc_expect_dialog", "contains": "x", "timeout_ms": 300})


def test_refusal_scenario_loads() -> None:
    scenario = ScenarioLoader().load_file(
        REPO / "scenarios/purchase/delivery_batch_b06_d08_refusals.yaml"
    )
    assert [s.id for s in scenario.steps] == [
        "db_b06_clear_etr_refused",
        "db_d08_received_qty_not_movable",
    ]
    for step in scenario.steps:
        assert all(a["type"] in bc_actions.BC_ACTIONS for a in step.params["actions"])
        assert posting_actions(step.params["actions"]) == []


def test_grid_and_field_checks_keep_expected_and_actual():
    from bc_ai_testing.bc_ui.actions import field_checks, grid_checks

    rows = [{"Line No.": "100000", "Remaining": "0"}]
    checks = grid_checks(rows, [{"where": {"Line No.": "100000"}, "values": {"Remaining": 5}}])
    assert checks == [
        {"check": "Line No.=100000: Remaining", "expected": 5, "actual": "0", "ok": False}
    ]
    assert grid_checks(rows, [{"where": {"Line No.": "9"}}])[0]["actual"] == "no row"
    ok = field_checks({"Status": "Released"}, {"Status": "Released"})
    assert ok[0]["ok"] is True


def test_run_report_written_with_status_and_checks(tmp_path):
    from datetime import datetime

    from bc_ai_testing.bc_ui.cli import _load_scenario
    from bc_ai_testing.bc_ui.report import (
        FAIL,
        INCOMPLETE,
        NOT_RUN,
        PASS,
        StepRecord,
        overall_status,
        records_under_test,
        write_run_report,
    )
    from bc_ai_testing.config.settings import Settings

    scenario = _load_scenario("purchase.delivery_batch.b06_d08_refusals")
    assert records_under_test(scenario) == ["26KPO0505"]
    check = {"check": "Remaining", "expected": 0, "actual": "0", "ok": True}
    steps = [
        StepRecord(
            "a",
            "first",
            PASS,
            1.2,
            actions=[{"type": "bc_read_grid", "ok": True, "duration_ms": 80, "checks": [check]}],
        ),
        StepRecord("b", "second", NOT_RUN, reason="changes data"),
    ]
    assert overall_status(steps) == INCOMPLETE
    assert overall_status([StepRecord("x", "x", FAIL)] + steps) == FAIL
    assert overall_status([steps[1]]) == NOT_RUN
    md, js = write_run_report(
        scenario, Settings(), steps, datetime.now().astimezone(), 3.0, out_dir=tmp_path
    )
    text = md.read_text("utf-8")
    assert "**Result: INCOMPLETE**" in text and "not a unit-test count" in text
    assert "DB-B06, DB-D08" in text and "| Remaining | 0 | 0 | yes |" in text
    assert "| `b` second | **NOT RUN** |" in text
    import json

    data = json.loads(js.read_text("utf-8"))
    assert data["kind"] == "business_central_scenario" and data["records"] == ["26KPO0505"]
    assert data["run_id"].startswith("DB-B06-DB-D08-") and data["run_id"].endswith("-001")
    assert md.name == f"{data['run_id']}.md"
    assert data["steps"][1]["status"] == "NOT RUN"
    assert data["api_verification"]["status"] == "not in this scenario"


@pytest.mark.asyncio
async def test_failed_check_and_screenshot_stay_on_that_run(tmp_path, monkeypatch) -> None:
    from datetime import UTC, datetime

    from bc_ai_testing.bc_ui.actions import ExpectationFailed
    from bc_ai_testing.bc_ui.cli import _load_scenario
    from bc_ai_testing.bc_ui.report import FAIL, StepRecord, write_run_report

    failed = {
        "check": "Line No.=100000: Direct Unit Cost",
        "expected": 10,
        "actual": "12.50",
        "ok": False,
    }

    async def fake_run(bc: Any, action: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        raise ExpectationFailed("Direct Unit Cost: expected 10, got '12.50'", [failed])

    monkeypatch.setattr(bc_actions, "run_bc_action", fake_run)

    class FakeBC:
        async def screenshot(self, path: Path, full_page: bool = False) -> str:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"\x89PNG-run")
            return str(path)

        async def info(self) -> dict[str, str]:
            return {"title": "PO 26KPO0505"}

    settings = _settings(data_dir=tmp_path, bc_web_client_url=BASE)
    adapter = PlaywrightAdapter(settings=settings, safety_gate=SafetyGate(settings=settings))
    result = await adapter._run_bc_action(
        FakeBC(), {"type": "bc_read_grid"}, tmp_path / "shots", "price", 0, {}
    )
    assert result["checks"][0]["actual"] == "12.50"
    original = result["screenshot"]
    missing = str(tmp_path / "nope.png")
    scenario = _load_scenario("purchase.delivery_batch.b06_d08_refusals")
    started = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    out = tmp_path / "reports"

    def record() -> StepRecord:
        return StepRecord(
            "price",
            "change invoiced price",
            FAIL,
            2.0,
            error=result["error"],
            actions=[dict(result)],
            screenshots=[original, missing],
        )

    md, js = write_run_report(scenario, settings, [record()], started, 2.0, out_dir=out)
    data = json.loads(js.read_text("utf-8"))
    saved = data["steps"][0]["actions"][0]["checks"][0]
    assert saved["check"] == failed["check"]
    assert saved["expected"] == 10 and saved["actual"] == "12.50" and saved["ok"] is False
    text = md.read_text("utf-8")
    assert "| 10 | 12.50 | **no** |" in text
    assert "Run ID: DB-B06-DB-D08-20261217-001" in text
    shot = data["steps"][0]["screenshots"][0]
    assert Path(shot).is_file() and Path(shot).read_bytes() == b"\x89PNG-run"
    assert Path(shot).parent.name == data["run_id"]
    assert data["steps"][0]["screenshots"][1].startswith("missing:")
    assert not Path(missing).exists()

    _, js2 = write_run_report(scenario, settings, [record()], started, 2.0, out_dir=out)
    data2 = json.loads(js2.read_text("utf-8"))
    assert data2["run_id"] == "DB-B06-DB-D08-20261217-002"
    shot2 = data2["steps"][0]["screenshots"][0]
    assert shot2 != shot and Path(shot2).parent.name == data2["run_id"]
    assert Path(shot2).read_bytes() == b"\x89PNG-run"


_API_YAML = """
id: purchase.api.expected_actual
name: API expected versus actual
description: fixture for the scenario report
area: purchase
version: "1.0"
adapters: [bc_api]
steps:
  - id: read_po
    name: Read the order
    adapter: bc_api
    operation: query
    requires_approval: false
    params:
      path: purchaseOrders
    assertions:
      - {name: order_number, path: value.0.number, operator: equals, expected: "26KPO0491"}
      - {name: order_status, path: value.0.status, operator: equals, expected: Open}
metadata:
  uat_ids: [DB-API]
  po: 26KPO0491
"""


@pytest.mark.asyncio
async def test_ui_run_records_api_expected_versus_actual(tmp_path: Path, monkeypatch) -> None:
    from bc_ai_testing.adapters.base import AdapterResult
    from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
    from bc_ai_testing.bc_ui import cli as ui_cli

    scenario = tmp_path / "api.yaml"
    scenario.write_text(_API_YAML, encoding="utf-8")

    async def fake_execute(self: Any, step: Any, context: Any) -> Any:
        return AdapterResult(
            success=True,
            output={"value": [{"number": "26KPO0491", "status": "Released"}]},
        )

    monkeypatch.setattr(BcApiAdapter, "execute", fake_execute)
    settings = _settings(
        data_dir=tmp_path,
        bc_web_client_url=BASE,
        bc_environment="FQ_08122026",
        bc_company_name="NEW MASQ-KSA",
    )
    code = await ui_cli._run_readonly(settings, str(scenario), [])
    assert code == 1
    folder = tmp_path / "reports" / "scenario-runs"
    data = json.loads(next(folder.glob("*.json")).read_text("utf-8"))
    assert data["result"] == "FAIL"
    assert data["run_id"].startswith("DB-API-")
    assert data["environment"] == "FQ_08122026" and data["company"] == "NEW MASQ-KSA"
    checks = {item["check"]: item for item in data["api_verification"]["checks"]}
    assert checks["order_number"] == {
        **checks["order_number"],
        "expected": "26KPO0491",
        "actual": "26KPO0491",
        "ok": True,
    }
    assert checks["order_status"]["expected"] == "Open"
    assert checks["order_status"]["actual"] == "Released"
    assert checks["order_status"]["ok"] is False
    assert data["api_verification"]["status"] == "recorded"
    text = next(folder.glob("*.md")).read_text("utf-8")
    assert "included" not in text
    assert "| order_status | Open | Released | **no** |" in text
    assert f"Run ID: {data['run_id']}" in text
    assert "Environment: FQ_08122026" in text and "Company: NEW MASQ-KSA" in text


@pytest.mark.asyncio
async def test_ui_run_skips_a_changing_api_step(tmp_path: Path, monkeypatch) -> None:
    from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
    from bc_ai_testing.bc_ui import cli as ui_cli

    scenario = tmp_path / "api.yaml"
    scenario.write_text(
        _API_YAML.replace("operation: query", "operation: update"),
        encoding="utf-8",
    )

    async def fake_execute(self: Any, step: Any, context: Any) -> Any:
        raise AssertionError("a changing API step must not run")

    monkeypatch.setattr(BcApiAdapter, "execute", fake_execute)
    settings = _settings(data_dir=tmp_path, bc_web_client_url=BASE)
    code = await ui_cli._run_readonly(settings, str(scenario), [])
    assert code == 0
    data = json.loads(
        next((tmp_path / "reports" / "scenario-runs").glob("*.json")).read_text("utf-8")
    )
    assert data["result"] == "NOT RUN"
    assert data["steps"][0]["status"] == "NOT RUN"
    assert "changes data" in data["steps"][0]["reason"]
    assert data["api_verification"] == {"status": "not run", "checks": []}


def test_present_and_absent_expectations():
    from bc_ai_testing.bc_ui.actions import field_checks, values_match

    assert values_match("10/01/2027", "<present>") and not values_match("", "<present>")
    assert not values_match(None, "<present>")
    assert values_match(None, "<absent>") and not values_match("30", "<absent>")
    checks = field_checks({"Earliest ETR": None}, {"Earliest ETR": "<present>"})
    assert checks[0]["ok"] is False and checks[0]["actual"] is None


def test_field_visibility_has_four_outcomes():
    """Absent, collapsed, not loaded, and visible-when-it-should-be-hidden stay distinct."""
    from bc_ai_testing.bc_ui.actions import field_checks
    from bc_ai_testing.bc_ui.client import (
        FIELD_ABSENT,
        FIELD_COLLAPSED,
        FIELD_NOT_LOADED,
        FIELD_VISIBLE,
        classify_field,
    )

    assert classify_field(None, None, opened=True, busy=False) == FIELD_ABSENT
    assert classify_field(None, None, opened=False, busy=False) == FIELD_ABSENT
    assert classify_field(None, "10/01/2027", opened=True, busy=False) == FIELD_COLLAPSED
    assert classify_field(None, None, opened=False, busy=True) == FIELD_NOT_LOADED
    assert classify_field("30", "30", opened=False, busy=False) == FIELD_VISIBLE

    absent = field_checks({"Reset": None}, {"Reset": "<absent>"}, {"Reset": FIELD_ABSENT})
    collapsed = field_checks(
        {"Earliest ETR": "10/01/2027"},
        {"Earliest ETR": "<present>"},
        {"Earliest ETR": FIELD_COLLAPSED},
    )
    collapsed_hidden = field_checks(
        {"Stage %": "30"},
        {"Stage %": "<absent>"},
        {"Stage %": FIELD_COLLAPSED},
    )
    not_loaded = field_checks(
        {"Earliest ETR": None},
        {"Earliest ETR": "<absent>"},
        {"Earliest ETR": FIELD_NOT_LOADED},
    )
    visible = field_checks(
        {"Advance Payment %": "30"},
        {"Advance Payment %": "<absent>"},
        {"Advance Payment %": FIELD_VISIBLE},
    )

    assert absent[0]["ok"] and absent[0]["outcome"] == FIELD_ABSENT
    assert collapsed[0]["ok"] and collapsed[0]["outcome"] == FIELD_COLLAPSED
    assert collapsed_hidden[0]["ok"] is False and collapsed_hidden[0]["outcome"] == FIELD_COLLAPSED
    assert not_loaded[0]["ok"] is False and not_loaded[0]["actual"] == "not loaded"
    assert not_loaded[0]["outcome"] == FIELD_NOT_LOADED
    assert visible[0]["ok"] is False and visible[0]["actual"] == "30"
    assert visible[0]["outcome"] == FIELD_VISIBLE


@pytest.mark.asyncio
async def test_read_fields_opens_collapsed_tabs_before_a_null_is_absence() -> None:
    """A null from a collapsed FastTab is not 'missing' until the tab has been opened."""
    from bc_ai_testing.bc_ui.client import FIELD_ABSENT, FIELD_COLLAPSED, BCPage

    bc = BCPage(object(), "http://example")
    log: list[str] = []
    opened = {"n": 0}

    async def js(call: str, *args: Any) -> Any:
        log.append(call)
        if call == "page":
            return {"busy": False, "ready": True}
        if call == "fields":
            if opened["n"]:
                return {"Earliest ETR": "10/01/2027", "Not On Header": None}
            return {"Earliest ETR": None, "Not On Header": None}
        if call == "fieldsShown":
            return {"Earliest ETR": True, "Not On Header": None}
        raise AssertionError(call)

    async def expand_fasttabs() -> int:
        log.append("expand")
        opened["n"] = 1
        return 1

    bc.js = js  # type: ignore[method-assign]
    bc.expand_fasttabs = expand_fasttabs  # type: ignore[method-assign]
    values = await bc.read_fields(["Earliest ETR", "Not On Header"])

    assert log == ["fields", "page", "expand", "fields", "fieldsShown"]
    assert values == {"Earliest ETR": "10/01/2027", "Not On Header": None}
    assert bc.field_states["Earliest ETR"] == FIELD_COLLAPSED
    assert bc.field_states["Not On Header"] == FIELD_ABSENT


@pytest.mark.asyncio
async def test_read_fields_idle_null_with_nothing_to_open_is_absent() -> None:
    from bc_ai_testing.bc_ui.client import FIELD_ABSENT, BCPage

    bc = BCPage(object(), "http://example")
    log: list[str] = []

    async def js(call: str, *args: Any) -> Any:
        log.append(call)
        if call == "page":
            return {"busy": False}
        if call == "fields":
            return {"Reset to Vendor Defaults": None}
        raise AssertionError(call)

    async def expand_fasttabs() -> int:
        log.append("expand")
        return 0

    bc.js = js  # type: ignore[method-assign]
    bc.expand_fasttabs = expand_fasttabs  # type: ignore[method-assign]
    values = await bc.read_fields(["Reset to Vendor Defaults"])
    assert log == ["fields", "page", "expand"]
    assert values["Reset to Vendor Defaults"] is None
    assert bc.field_states["Reset to Vendor Defaults"] == FIELD_ABSENT


@pytest.mark.asyncio
async def test_read_fields_busy_null_is_not_loaded_and_does_not_open_tabs() -> None:
    from bc_ai_testing.bc_ui.actions import field_checks
    from bc_ai_testing.bc_ui.client import FIELD_NOT_LOADED, BCPage

    bc = BCPage(object(), "http://example")
    log: list[str] = []

    async def js(call: str, *args: Any) -> Any:
        log.append(call)
        if call == "page":
            return {"busy": True}
        if call == "fields":
            return {"Earliest ETR": None}
        raise AssertionError(call)

    async def expand_fasttabs() -> int:
        log.append("expand")
        return 1

    bc.js = js  # type: ignore[method-assign]
    bc.expand_fasttabs = expand_fasttabs  # type: ignore[method-assign]
    values = await bc.read_fields(["Earliest ETR"])
    assert log == ["fields", "page"]
    assert values["Earliest ETR"] is None
    assert bc.field_states["Earliest ETR"] == FIELD_NOT_LOADED
    checks = field_checks(values, {"Earliest ETR": "<absent>"}, bc.field_states)
    assert checks[0]["ok"] is False and checks[0]["outcome"] == FIELD_NOT_LOADED


def test_pass_needs_every_uat_checklist_line(tmp_path):
    from types import SimpleNamespace

    from bc_ai_testing.bc_ui.report import (
        FAIL,
        INCOMPLETE,
        PASS,
        StepRecord,
        checklist_coverage,
        final_status,
    )

    ok = [StepRecord("a", "a", PASS)]
    bare = SimpleNamespace(metadata={"uat_ids": ["DB-X"]}, steps=[])
    assert final_status(bare, ok) == INCOMPLETE  # UAT scenario with no checklist
    mapped = SimpleNamespace(
        metadata={"uat_ids": ["DB-X"], "uat_checklist": [{"item": "main rule", "step": "a"}]},
        steps=[],
    )
    assert final_status(mapped, ok) == PASS
    partial = SimpleNamespace(
        metadata={
            "uat_ids": ["DB-X"],
            "uat_checklist": [
                {"item": "main rule", "step": "a"},
                {"item": "colour", "not_checked": "by eye"},
            ],
        },
        steps=[],
    )
    assert final_status(partial, ok) == INCOMPLETE
    assert checklist_coverage(partial, ok)[1]["why"] == "by eye"
    assert final_status(partial, [StepRecord("a", "a", FAIL)]) == FAIL
    no_uat = SimpleNamespace(metadata={}, steps=[])
    assert final_status(no_uat, ok) == PASS


def test_uat_scenarios_map_every_checklist_step():
    """Every uat_checklist step id must exist in its scenario."""
    import yaml

    for path in (REPO / "scenarios").rglob("*.yaml"):
        data = yaml.safe_load(path.read_text("utf-8")) or {}
        ids = {s.get("id") for s in data.get("steps") or []}
        for entry in (data.get("metadata") or {}).get("uat_checklist") or []:
            if isinstance(entry, dict) and entry.get("step"):
                assert entry["step"] in ids, f"{path.name}: unknown step {entry['step']}"


def test_read_fasttabs_action_checks_present_and_absent():
    import asyncio

    from bc_ai_testing.bc_ui.actions import ExpectationFailed, run_bc_action
    from bc_ai_testing.core.policy_engine import READONLY_UI_ACTION_TYPES

    class Tabs:
        async def fasttabs(self):
            return [
                {"caption": "General", "expanded": True},
                {"caption": "ETR Revisions", "expanded": False},
            ]

    assert "bc_read_fasttabs" in READONLY_UI_ACTION_TYPES
    ok = asyncio.run(
        run_bc_action(
            Tabs(),
            {"type": "bc_read_fasttabs", "expect": {"present": ["General"]}},
            screenshot_dir=None,
            step_id="t",
            index=0,
        )
    )
    assert ok["checks"][0]["ok"] is True
    try:
        asyncio.run(
            run_bc_action(
                Tabs(),
                {"type": "bc_read_fasttabs", "expect": {"absent": ["ETR Revisions"]}},
                screenshot_dir=None,
                step_id="t",
                index=0,
            )
        )
    except ExpectationFailed as exc:
        assert exc.checks[0]["actual"] == "shown"
    else:
        raise AssertionError("expected a failure")


def test_set_cell_fails_when_value_not_taken():
    import asyncio

    from bc_ai_testing.bc_ui.actions import run_bc_action
    from bc_ai_testing.bc_ui.client import BCUIError

    class Locked:
        def __init__(self, after):
            self.after = after

        async def set_cell(self, grid, key_col, key_val, column, value):
            return {"before": "4", "after": self.after, "page": {"dialogs": [], "errors": []}}

        async def errors(self):
            return []

    act = {"type": "bc_set_cell", "grid": "Lines", "key": {"Line No.": 10000},
           "column": "Quantity", "value": "14"}
    kw = {"screenshot_dir": None, "step_id": "t", "index": 0}
    try:
        asyncio.run(run_bc_action(Locked("4"), act, **kw))
    except BCUIError as exc:
        assert "read-only" in str(exc)
    else:
        raise AssertionError("a value that was not taken must fail")
    ok = asyncio.run(run_bc_action(Locked("14.00"), act, **kw))
    assert ok["after"] == "14.00"
    asyncio.run(run_bc_action(Locked("4"), {**act, "check_value": False}, **kw))


def test_hidden_fasttab_and_hidden_field_count_as_not_shown():
    """BC keeps a Visible = false group in the page, hidden, with its values. A hide-check
    must pass on it, a show-check must fail (26KPO0473 batch order, 2026-12-17)."""
    import asyncio

    from bc_ai_testing.bc_ui.actions import ExpectationFailed, field_checks, run_bc_action

    class Tabs:
        async def fasttabs(self):
            return [
                {"caption": "General", "expanded": True, "visible": True},
                {"caption": "ETR Revisions", "expanded": False, "visible": False},
            ]

    kw = {"screenshot_dir": None, "step_id": "t", "index": 0}
    ok = asyncio.run(run_bc_action(
        Tabs(), {"type": "bc_read_fasttabs", "expect": {"absent": ["ETR Revisions"]}}, **kw))
    assert ok["checks"][0]["ok"] is True and ok["checks"][0]["actual"] == "hidden"
    assert ok["hidden_fasttabs"] == ["ETR Revisions"]
    try:
        asyncio.run(run_bc_action(
            Tabs(), {"type": "bc_read_fasttabs", "expect": {"present": ["ETR Revisions"]}}, **kw))
    except ExpectationFailed:
        pass
    else:
        raise AssertionError("a hidden tab is not shown")

    checks = field_checks(
        {"Initial ETR": "20/02/2027", "Earliest ETR": "10/01/2027"},
        {"Initial ETR": "<absent>", "Earliest ETR": "<present>"},
        {"Initial ETR": "hidden", "Earliest ETR": "visible"},
    )
    assert [c["ok"] for c in checks] == [True, True]
    assert checks[0]["outcome"] == "hidden"
    shown = field_checks({"Initial ETR": "20/02/2027"}, {"Initial ETR": "<present>"},
                         {"Initial ETR": "hidden"})
    assert shown[0]["ok"] is False
