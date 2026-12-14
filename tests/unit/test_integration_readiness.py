"""Regression tests for approval recovery, business verification, and real adapter fixtures."""

from __future__ import annotations

import errno
import json
from pathlib import Path

import httpx
import pytest

from bc_ai_testing.adapters.al_runner.adapter import AlRunnerAdapter
from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter
from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.adapters.playwright.baseline import baseline_is_measured
from bc_ai_testing.adapters.playwright.session_policy import persistent_browser_allowed
from bc_ai_testing.adapters.test_toolkit.contract import is_business_outcome, parse_al_runtests_document
from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.execution_engine import ExecutionEngine
from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.core.transport_classification import classify_transport_failure
from bc_ai_testing.core.write_failures import WriteFailureKind
from bc_ai_testing.mcp_server.tools.registry import register_tools
from bc_ai_testing.models.approval import ApprovalStatus
from bc_ai_testing.models.execution import StepResultStatus
from bc_ai_testing.models.execution import TestRunStatus as RunStatus
from bc_ai_testing.models.plan import PlanStatus, TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import (
    AdapterType,
    AssertionOperator,
    AssertionSpec,
    OperationKind,
)
from tests.conftest import make_test_approval_decision
from tests.unit.test_phase01_contract import _run_bridge
from tests.unit.test_safety_p0 import _gate, _human_approve, _plan_with_step, _repo, _settings

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
_EXPECTED = {
    "codeunit_id": 50100,
    "method_name": "TestCreate",
    "company_name": "CRONUS",
    "test_run_id": "run-100",
}


def _caused(error: BaseException, cause: BaseException) -> BaseException:
    error.__cause__ = cause
    return error


def test_only_a_proven_connection_refusal_may_release() -> None:
    refused = OSError(10061, "refused")
    refused.errno = 10061
    refused.winerror = 10061
    assert (
        classify_transport_failure(_caused(httpx.ConnectError("failed"), refused))
        == WriteFailureKind.CONNECTION_NOT_ESTABLISHED
    )

    reset = OSError(errno.ECONNRESET, "reset")
    reset.errno = errno.ECONNRESET
    assert (
        classify_transport_failure(_caused(httpx.ConnectError("failed"), reset))
        == WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN
    )
    assert (
        classify_transport_failure(httpx.ConnectError("refused"))
        == WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN
    )
    assert (
        classify_transport_failure(httpx.ConnectTimeout("timed out"))
        == WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN
    )
    assert (
        classify_transport_failure(httpx.ReadTimeout("timed out"))
        == WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN
    )
    nested = _caused(httpx.ConnectError("All connection attempts failed"), httpx.ConnectTimeout("timed out"))
    assert classify_transport_failure(nested) == WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN


@pytest.mark.asyncio
async def test_proven_refusal_releases_and_a_nested_timeout_does_not(tmp_path, monkeypatch) -> None:
    refused = OSError(10061, "refused")
    refused.errno = 10061
    refused.winerror = 10061
    released, approval, calls = await _run_bridge(
        tmp_path,
        monkeypatch,
        payload={},
        error=_caused(httpx.ConnectError("failed"), refused),
    )
    assert released.success is False
    assert approval.status == ApprovalStatus.APPROVED
    assert approval.consumed_at is None
    assert calls == 1

    held, held_approval, held_calls = await _run_bridge(
        tmp_path,
        monkeypatch,
        payload={},
        error=_caused(httpx.ConnectError("All connection attempts failed"), httpx.ConnectTimeout("timed out")),
    )
    assert held.success is False
    assert held_approval.status == ApprovalStatus.IN_FLIGHT
    assert held_approval.consumed_at is None
    assert held_calls == 1


class _TwoStepAdapter(BaseAdapter):
    adapter_type = AdapterType.BC_API

    def __init__(self, read_output: dict) -> None:
        super().__init__()
        self._read_output = read_output

    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        if step.operation == OperationKind.CREATE:
            return AdapterResult(
                success=True,
                output={"id": "so-1", "business_verification": "complete"},
            )
        return AdapterResult(success=True, output=self._read_output)


def _two_step_plan() -> TestPlan:
    write = TestPlanStep(
        id="write",
        name="write",
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        requires_approval=True,
        params={"path": "salesOrders", "expect_identity": {"number": "S-100", "company": "TEST CO"}},
        assertions=[AssertionSpec(name="id exists", path="id", operator=AssertionOperator.EXISTS)],
        order=0,
    )
    read = TestPlanStep(
        id="read",
        name="read",
        adapter=AdapterType.BC_API,
        operation=OperationKind.QUERY,
        requires_approval=False,
        approved=True,
        params={"path": "salesOrders"},
        assertions=[AssertionSpec(name="rows exist", path="value", operator=AssertionOperator.EXISTS)],
        order=1,
    )
    return TestPlan(
        title="verify",
        objective="o",
        natural_language_request="r",
        steps=[write, read],
    )


async def _execute_two_step(orchestrator: TestOrchestrator, read_output: dict):
    adapter = _TwoStepAdapter(read_output)
    orchestrator.execution._engines[AdapterType.BC_API.value] = adapter  # noqa: SLF001
    plan = _two_step_plan()
    orchestrator.repository.save_plan(plan)
    orchestrator.submit_plan_for_approval(plan.id)
    for request in orchestrator.list_pending_approvals(plan.id):
        orchestrator.decide_approval(
            make_test_approval_decision(request.id, approvals=orchestrator.approvals)
        )
    return await orchestrator.execute_plan(plan.id)


@pytest.mark.asyncio
async def test_later_assertion_cannot_turn_unknown_into_passed(orchestrator: TestOrchestrator) -> None:
    run = await _execute_two_step(
        orchestrator,
        {"value": [{"number": "S-100"}], "business_verification": "complete"},
    )
    assert run.status == RunStatus.UNKNOWN
    assert run.status != RunStatus.PASSED
    assert run.step_results[0].status == StepResultStatus.UNKNOWN
    assert run.step_results[0].business_verification == "absent"
    assert run.step_results[0].output["business_verification"] == "complete"
    assert run.step_results[1].assertion_results
    assert run.step_results[1].assertion_results[0]["outcome"] == "passed"
    assert orchestrator.get_plan(run.plan_id).status != PlanStatus.COMPLETED
    report = Path(run.report_paths[0]).read_text(encoding="utf-8")
    assert "Business verification complete: 0" in report
    assert "Business verification: `absent`" in report


@pytest.mark.asyncio
async def test_independent_read_can_complete_business_verification(
    orchestrator: TestOrchestrator,
) -> None:
    run = await _execute_two_step(
        orchestrator,
        {
            "verification_source": "independent_read",
            "identity": {"number": "S-100", "company": "TEST CO"},
            "value": [{"number": "S-100"}],
        },
    )
    assert run.status == RunStatus.PASSED
    assert run.step_results[0].business_verification == "complete"
    assert run.step_results[0].status == StepResultStatus.PASSED
    assert orchestrator.get_plan(run.plan_id).status == PlanStatus.COMPLETED


@pytest.mark.asyncio
async def test_mismatched_independent_read_stays_unknown(orchestrator: TestOrchestrator) -> None:
    run = await _execute_two_step(
        orchestrator,
        {
            "verification_source": "independent_read",
            "identity": {"number": "S-100", "company": "OTHER"},
            "value": [{"number": "S-100"}],
        },
    )
    assert run.status == RunStatus.UNKNOWN
    assert run.step_results[0].business_verification == "absent"
    assert orchestrator.get_plan(run.plan_id).status != PlanStatus.COMPLETED


def _load_toolkit(name: str) -> dict:
    return json.loads((_FIXTURES / "test_toolkit" / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("name", "exit_code", "reason"),
    [
        ("skipped.json", 0, "skipped_tests_are_not_a_complete_pass"),
        ("missing_results.json", 0, "missing_results"),
        ("incomplete.json", 0, "incomplete_results"),
        ("identity_mismatch.json", 0, "identity_mismatch"),
        ("exit_zero_row_failed.json", 0, "toolkit_failed"),
    ],
)
def test_toolkit_fixtures_cannot_produce_a_business_outcome(name: str, exit_code: int, reason: str) -> None:
    judgement = parse_al_runtests_document(_load_toolkit(name), expected=_EXPECTED, exit_code=exit_code)
    assert judgement["success"] is False
    assert judgement["business_verification"] == "absent"
    assert judgement["reason"] == reason
    assert is_business_outcome(judgement) is False


def test_clean_toolkit_fixture_is_an_engine_pass_only() -> None:
    judgement = parse_al_runtests_document(_load_toolkit("clean_pass.json"), expected=_EXPECTED, exit_code=0)
    assert judgement["success"] is True
    assert judgement["engine_status"] == "passed"
    assert judgement["business_verification"] == "absent"
    assert is_business_outcome(judgement) is False
    assert judgement["results"][0]["codeunitId"] == 50100
    assert judgement["results"][0]["methodName"] == "TestCreate"
    assert judgement["results"][0]["status"] == "Passed"
    assert judgement["results"][0]["durationMs"] == 15


def _runner_project(tmp_path: Path, name: str = "proj", **spec: object) -> Path:
    project = tmp_path / name
    project.mkdir()
    (project / "runner_result.json").write_text(json.dumps(spec), encoding="utf-8")
    return project


@pytest.mark.asyncio
async def test_al_runner_fixture_executes_and_is_not_a_business_pass(tmp_path) -> None:
    project = _runner_project(tmp_path, exit_code=0, passed=1, flagged_passes=0, not_run=0)
    script = _FIXTURES / "al_runner" / "fake_runner.py"
    settings = _settings(enable_al_runner=True, al_runner_bin=str(script))
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(
        OperationKind.CUSTOM,
        AdapterType.AL_RUNNER,
        params={"project": str(project)},
    )
    _human_approve(approvals, plan, step)
    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={AdapterType.BC_API: _TwoStepAdapter({})},
    )
    result = await engine.execute(plan)
    argv = json.loads((project / "argv.json").read_text(encoding="utf-8"))
    assert "--allow-not-run" not in argv
    assert "test" in argv
    assert "--project" in argv
    assert result.status == RunStatus.UNKNOWN
    assert result.status != RunStatus.PASSED
    assert result.steps[0].engine_status == "passed"
    assert result.steps[0].business_verification == "absent"
    assert result.steps[0].output["clean_pass"] is True
    stored = approvals._repo.list_approvals_for_plan(plan.id)  # noqa: SLF001
    assert stored[0].status == ApprovalStatus.CONSUMED


@pytest.mark.asyncio
async def test_al_runner_flagged_pass_and_timeout_do_not_pass(tmp_path) -> None:
    project = _runner_project(tmp_path, exit_code=0, passed=1, flagged_passes=2, not_run=0)
    script = str(_FIXTURES / "al_runner" / "fake_runner.py")
    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(OperationKind.CUSTOM, AdapterType.AL_RUNNER, params={"project": str(project)})
    _human_approve(approvals, plan, step)
    flagged = await AlRunnerAdapter(settings=settings, safety_gate=gate, binary=script).execute(
        step, AdapterContext(plan=plan)
    )
    assert flagged.success is False
    assert flagged.output["business_verification"] == "absent"
    assert flagged.output["engine_status"] == "passed_flagged"

    slow = _runner_project(
        tmp_path,
        "slow",
        exit_code=0,
        passed=1,
        flagged_passes=0,
        not_run=0,
        sleep_seconds=2,
    )
    slow_plan, slow_step = _plan_with_step(
        OperationKind.CUSTOM,
        AdapterType.AL_RUNNER,
        params={"project": str(slow)},
    )
    _human_approve(approvals, slow_plan, slow_step)
    timed = await AlRunnerAdapter(
        settings=settings,
        safety_gate=gate,
        binary=script,
        timeout_seconds=0.4,
    ).execute(slow_step, AdapterContext(plan=slow_plan))
    assert timed.success is False
    assert timed.output["ambiguous"] is True
    assert (slow / "started.txt").read_text(encoding="utf-8") == "1"
    stored = approvals._repo.list_approvals_for_plan(slow_plan.id)  # noqa: SLF001
    assert stored[0].status == ApprovalStatus.IN_FLIGHT


def test_playwright_reuse_stays_off_without_a_measured_baseline() -> None:
    assert baseline_is_measured(None) is False
    assert baseline_is_measured({"source": "estimated", "phases_ms": {"browser_launch_ms": 1}}) is False
    assert Settings.model_fields["enable_persistent_browser"].default is False
    measured = {
        "source": "measured-chromium",
        "phases_ms": {
            "browser_launch_ms": 1,
            "new_page_ms": 1,
            "goto_ms": 1,
            "actions_ms": 1,
            "screenshot_ms": 1,
            "browser_close_ms": 1,
        },
    }
    assert baseline_is_measured(measured) is True
    assert (
        persistent_browser_allowed(
            stored_runs_with_phase_timings=1,
            baseline_measured=True,
            enabled=False,
        )
        is False
    )
    adapter_source = Path(PlaywrightAdapter.execute.__code__.co_filename).read_text(encoding="utf-8")
    assert "launch_persistent_context" not in adapter_source


class _GuardClient:
    def resolve_url(self, path: str) -> str:
        return f"https://api.businesscentral.dynamics.com/v2.0/x/{path}"

    def bind_operation_fingerprint(self, fingerprint: str | None) -> None:
        return None

    async def get(self, *args: object, **kwargs: object) -> dict:
        raise AssertionError("MCP execute called Business Central")

    async def post(self, *args: object, **kwargs: object) -> dict:
        raise AssertionError("MCP execute called Business Central")

    async def patch(self, *args: object, **kwargs: object) -> dict:
        raise AssertionError("MCP execute called Business Central")

    async def delete(self, *args: object, **kwargs: object) -> dict:
        raise AssertionError("MCP execute called Business Central")


def _mcp(orchestrator: TestOrchestrator):
    class FakeMcp:
        def __init__(self) -> None:
            self.tools: dict = {}

        def tool(self):
            def decorator(fn):  # type: ignore[no-untyped-def]
                self.tools[fn.__name__] = fn
                return fn

            return decorator

    mcp = FakeMcp()
    register_tools(mcp, orchestrator)
    return mcp


@pytest.mark.asyncio
async def test_mcp_mutation_paths_stay_closed(orchestrator: TestOrchestrator) -> None:
    orchestrator.execution._engines[AdapterType.BC_API.value] = BcApiAdapter(  # noqa: SLF001
        client=_GuardClient(),
        safety_gate=orchestrator.safety_gate,
    )
    plan, step = _plan_with_step(OperationKind.CREATE)
    orchestrator.repository.save_plan(plan)
    plan.status = PlanStatus.APPROVED
    orchestrator.repository.save_plan(plan)
    mcp = _mcp(orchestrator)
    with pytest.raises(PermissionError):
        await mcp.tools["execute_test_plan"](plan.id)
    with pytest.raises(PermissionError, match="MCP agents cannot approve"):
        mcp.tools["decide_approval"](request_id="req", approved=True, decided_by="human")

    step.approved = True
    plan.steps = [step]
    plan.status = PlanStatus.APPROVED
    orchestrator.repository.save_plan(plan)
    run = await mcp.tools["execute_test_plan"](plan.id)
    assert run["status"] != "passed"
    assert orchestrator.settings.enable_al_mcp is False
    assert orchestrator.settings.enable_evaluation is False
    assert orchestrator.settings.enable_performance_toolkit is False
    assert orchestrator.settings.enable_computer_use is False
    assert orchestrator.settings.test_allow_posting is False
    assert orchestrator.settings.test_allow_irreversible is False
    assert orchestrator.settings.test_allow_destructive is False
