"""Phase 0.1 and the shared result contract. No Business Central calls."""

from __future__ import annotations

import httpx
import pytest

from bc_ai_testing.adapters.al_runner.adapter import AlRunnerAdapter
from bc_ai_testing.adapters.al_runner.translate import build_al_runner_command, classify_al_runner_exit
from bc_ai_testing.adapters.al_test.adapter import AlTestAdapter
from bc_ai_testing.adapters.al_test.response import interpret_al_bridge_payload
from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter, ExecutionDisposition
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.adapters.playwright.session_policy import persistent_browser_allowed
from bc_ai_testing.adapters.test_toolkit.contract import judge_test_toolkit
from bc_ai_testing.core.engine_selector import resolve_step_engine
from bc_ai_testing.core.execution_engine import ExecutionEngine
from bc_ai_testing.core.investigator import Investigator
from bc_ai_testing.core.result_contract import classify_executed_step
from bc_ai_testing.core.sandbox_discovery import SandboxDiscoveryService
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.core.write_failures import WriteFailureKind, WriteTransportError
from bc_ai_testing.models.approval import ApprovalStatus
from bc_ai_testing.models.discovery import DiscoveryStatus
from bc_ai_testing.models.execution import StepResultStatus
from bc_ai_testing.models.execution import TestRunStatus as RunStatus
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, EvidenceLevel, OperationKind
from bc_ai_testing.core.safety_gate import WriteIntent
from tests.conftest import TEST_ENV_ID
from tests.unit.test_safety_p0 import _api_url, _gate, _human_approve, _plan_with_step, _repo, _settings


def test_string_false_is_not_a_boolean_pass() -> None:
    with pytest.raises(WriteTransportError) as caught:
        interpret_al_bridge_payload({"passed": "false", "executed": "false"})
    assert caught.value.kind == WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN


@pytest.mark.parametrize(
    "payload",
    [
        None,
        ["passed"],
        "false",
        0,
        {},
        {"passed": True},
        {"executed": True},
        {"passed": "true", "executed": True},
        {"passed": 1, "executed": 1},
        {"passed": True, "executed": False},
        {"passed": True, "success": False, "executed": True},
        {"passed": False, "success": True, "executed": True},
        {"passed": False, "success": "false", "executed": True},
    ],
)
def test_malformed_bridge_payloads_are_ambiguous(payload: object) -> None:
    with pytest.raises(WriteTransportError) as caught:
        interpret_al_bridge_payload(payload)
    assert caught.value.kind == WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN


def test_definitive_bridge_booleans_are_accepted() -> None:
    failed = interpret_al_bridge_payload({"passed": False, "executed": True})
    assert failed.passed is False and failed.executed is True
    passed = interpret_al_bridge_payload({"passed": True, "executed": True, "success": True})
    assert passed.passed is True and passed.executed is True
    not_run = interpret_al_bridge_payload({"passed": False, "executed": False, "success": False})
    assert not_run.executed is False and not_run.passed is False


def _install_bridge(monkeypatch: pytest.MonkeyPatch, *, payload: object, status_code: int = 200, error: Exception | None = None, bad_json: bool = False) -> dict[str, int]:
    calls = {"n": 0}

    class Response:
        def __init__(self) -> None:
            self.status_code = status_code

        def json(self) -> object:
            if bad_json:
                raise ValueError("not json")
            return payload

    class Client:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *args: object) -> bool:
            return False

        async def post(self, *args: object, **kwargs: object) -> Response:
            calls["n"] += 1
            if error is not None:
                raise error
            return Response()

    monkeypatch.setattr("bc_ai_testing.adapters.al_test.adapter.httpx.AsyncClient", Client)
    return calls


async def _run_bridge(tmp_path, monkeypatch, **bridge: object):
    calls = _install_bridge(monkeypatch, **bridge)  # type: ignore[arg-type]
    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(
        OperationKind.CUSTOM,
        AdapterType.AL_TEST,
        params={"codeunit": 50100, "method": "TestProductionOrderCreate"},
    )
    _human_approve(approvals, plan, step)
    adapter = AlTestAdapter(
        settings=settings,
        endpoint="https://al-bridge.test.local/run",
        safety_gate=gate,
    )
    result = await adapter.execute(step, AdapterContext(plan=plan))
    stored = approvals._repo.list_approvals_for_plan(plan.id)  # noqa: SLF001
    return result, stored[0], calls["n"]


@pytest.mark.asyncio
async def test_contradictory_bridge_stays_in_flight_and_is_not_retried(tmp_path, monkeypatch) -> None:
    result, approval, calls = await _run_bridge(
        tmp_path,
        monkeypatch,
        payload={"passed": True, "success": False, "executed": True},
    )
    assert result.success is False
    assert result.output["ambiguous"] is True
    assert approval.status == ApprovalStatus.IN_FLIGHT
    assert approval.consumed_at is None
    assert calls == 1


@pytest.mark.asyncio
async def test_string_false_bridge_does_not_pass(tmp_path, monkeypatch) -> None:
    result, approval, calls = await _run_bridge(
        tmp_path,
        monkeypatch,
        payload={"passed": "false", "executed": True, "success": "false"},
    )
    assert result.success is False
    assert approval.status == ApprovalStatus.IN_FLIGHT
    assert calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bridge",
    [
        {"payload": ["not", "an", "object"]},
        {"payload": {"passed": True}},
        {"payload": None, "bad_json": True},
        {"payload": {}, "status_code": 500},
        {"payload": {}, "error": httpx.TimeoutException("timed out")},
    ],
)
async def test_transport_and_body_failures_never_pass(tmp_path, monkeypatch, bridge: dict) -> None:
    result, approval, calls = await _run_bridge(tmp_path, monkeypatch, **bridge)
    assert result.success is False
    assert approval.status == ApprovalStatus.IN_FLIGHT
    assert approval.consumed_at is None
    assert calls == 1


@pytest.mark.asyncio
async def test_uncertain_connect_error_stays_in_flight(tmp_path, monkeypatch) -> None:
    result, approval, calls = await _run_bridge(
        tmp_path,
        monkeypatch,
        payload={},
        error=httpx.ConnectError("refused"),
    )
    assert result.success is False
    assert approval.status == ApprovalStatus.IN_FLIGHT
    assert approval.consumed_at is None
    assert calls == 1


@pytest.mark.asyncio
async def test_definitive_bridge_failure_is_known_and_not_a_pass(tmp_path, monkeypatch) -> None:
    result, approval, _calls = await _run_bridge(
        tmp_path,
        monkeypatch,
        payload={"passed": False, "executed": True},
    )
    assert result.success is False
    assert result.output["ambiguous"] is False
    assert result.output["executed"] is True
    assert approval.status == ApprovalStatus.CONSUMED


@pytest.mark.asyncio
async def test_engine_success_on_a_write_is_not_a_business_pass(tmp_path) -> None:
    class Wrote(BaseAdapter):
        adapter_type = AdapterType.BC_API

        async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
            return AdapterResult(success=True, output={"id": "created"}, disposition=ExecutionDisposition.EXECUTED)

    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(OperationKind.CREATE)
    _human_approve(approvals, plan, step)
    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={AdapterType.BC_API: Wrote(safety_gate=gate)},
    )
    result = await engine.execute(plan)
    assert result.status == RunStatus.UNKNOWN
    assert result.status != RunStatus.PASSED
    assert result.steps[0].engine_status == "passed"
    assert result.steps[0].business_verification == "absent"
    assert result.steps[0].status == StepResultStatus.UNKNOWN


@pytest.mark.asyncio
async def test_a_refused_engine_does_not_start_another(tmp_path) -> None:
    calls = {"n": 0}

    class Counting(BaseAdapter):
        adapter_type = AdapterType.BC_API

        async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
            calls["n"] += 1
            return AdapterResult(success=True, output={"value": []})

    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))
    step = TestPlanStep(
        id="two-engines",
        name="two",
        adapter=AdapterType.BC_API,
        operation=OperationKind.QUERY,
        requires_approval=False,
        approved=True,
        params={"engines": ["bc_api", "playwright"]},
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={AdapterType.BC_API: Counting(safety_gate=gate)},
    )
    result = await engine.execute(plan)
    assert calls["n"] == 0
    assert result.status == RunStatus.FAILED
    assert result.steps[0].status == StepResultStatus.ERROR
    assert "exactly one engine" in (result.steps[0].error or "")


def test_disabled_optional_engine_is_not_replaced() -> None:
    settings = _settings()
    step = TestPlanStep(
        id="runner",
        name="runner",
        adapter=AdapterType.BC_API,
        operation=OperationKind.QUERY,
        engine_id="al_runner",
        requires_approval=False,
        approved=True,
    )
    with pytest.raises(Exception, match="disabled"):
        resolve_step_engine(step, settings)


def test_optional_engines_stay_off_and_unconstructed(tmp_path) -> None:
    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))

    class Idle(BaseAdapter):
        adapter_type = AdapterType.BC_API

        async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
            raise AssertionError("optional engine construction must not run a step")

    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={AdapterType.BC_API: Idle(safety_gate=gate)},
    )
    assert settings.enable_al_runner is False
    assert settings.enable_test_toolkit is False
    assert settings.enable_al_mcp is False
    assert settings.enable_evaluation is False
    assert settings.enable_performance_toolkit is False
    assert settings.enable_computer_use is False
    assert "al_mcp" not in engine._engines  # noqa: SLF001
    assert "evaluation" not in engine._engines  # noqa: SLF001
    assert "performance" not in engine._engines  # noqa: SLF001
    assert "computer_use" not in engine._engines  # noqa: SLF001


def test_mutating_business_outcome_is_unknown_until_an_independent_read() -> None:
    step = TestPlanStep(
        id="s",
        name="s",
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        evidence_level=EvidenceLevel.BUSINESS_OUTCOME,
    )
    status, engine_status, business = classify_executed_step(step, mutating=True)
    assert status == StepResultStatus.UNKNOWN
    assert engine_status == "passed"
    assert business == "absent"


def test_nested_placeholder_is_replaced() -> None:
    class Resolver(BaseAdapter):
        adapter_type = AdapterType.BC_API

        async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
            return AdapterResult(success=True)

    step = TestPlanStep(
        id="s",
        name="s",
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params={"body": {"customerNumber": "{{customer_number}}"}},
    )
    context = AdapterContext()
    context.variables["customer_number"] = "C-100"
    resolved = Resolver().resolve_params(step, context)
    assert resolved["body"]["customerNumber"] == "C-100"


@pytest.mark.asyncio
async def test_delete_requires_its_own_switch(tmp_path) -> None:
    settings = _settings(test_allow_posting=True, test_allow_irreversible=True, test_allow_destructive=False)
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(OperationKind.DELETE, params={"path": "customers(1)"})
    _human_approve(approvals, plan, step)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.DELETE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_api_url("customers(1)"),
    )
    with pytest.raises(PermissionError, match="TEST_ALLOW_DESTRUCTIVE"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_destructive_switch_does_not_allow_posting_or_release(tmp_path) -> None:
    settings = _settings(test_allow_posting=False, test_allow_irreversible=False, test_allow_destructive=True)
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(OperationKind.POST)
    _human_approve(approvals, plan, step)
    post_intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.POST,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_api_url(),
    )
    with pytest.raises(PermissionError, match="TEST_ALLOW_POSTING"):
        await gate.assert_write_allowed(post_intent)

    release_plan, release_step = _plan_with_step(OperationKind.RELEASE)
    _human_approve(approvals, release_plan, release_step)
    release_intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.RELEASE,
        params=release_step.params,
        plan=release_plan,
        step=release_step,
        request_url=_api_url(),
    )
    with pytest.raises(PermissionError, match="TEST_ALLOW_IRREVERSIBLE"):
        await gate.assert_write_allowed(release_intent)


@pytest.mark.asyncio
async def test_destructive_switch_blocks_discovery() -> None:
    settings = _settings(test_allow_destructive=True)
    service = SandboxDiscoveryService(
        settings=settings,
        type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
    )
    report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert report.test_allow_destructive is True
    assert any("TEST_ALLOW_DESTRUCTIVE" in error for error in report.errors)


def test_al_runner_contract_rejects_allow_not_run_and_a_missing_binary() -> None:
    with pytest.raises(ValueError, match="--allow-not-run"):
        build_al_runner_command("al-runner", "C:/ext", ["--allow-not-run"])
    command = build_al_runner_command("al-runner", "C:/ext")
    assert "--allow-not-run" not in command
    flagged = classify_al_runner_exit(0, flagged_passes=2)
    assert flagged["clean_pass"] is False
    assert flagged["business_verification"] == "absent"
    not_run = classify_al_runner_exit(7)
    assert not_run["success"] is False
    assert not_run["engine_status"] == "not_run"


@pytest.mark.asyncio
async def test_missing_al_runner_binary_does_not_consume_approval(tmp_path) -> None:
    settings = _settings(enable_al_runner=True, al_runner_bin="")
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(
        OperationKind.CUSTOM,
        AdapterType.AL_RUNNER,
        params={"project": "C:/ext"},
    )
    _human_approve(approvals, plan, step)

    class Idle(BaseAdapter):
        adapter_type = AdapterType.BC_API

        async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
            raise AssertionError("missing AL Runner must not fall through to another adapter")

    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={AdapterType.BC_API: Idle(safety_gate=gate)},
    )
    result = await engine.execute(plan)
    assert result.status == RunStatus.NOT_RUN
    assert result.status != RunStatus.PASSED
    stored = approvals._repo.list_approvals_for_plan(plan.id)  # noqa: SLF001
    assert stored[0].status == ApprovalStatus.APPROVED
    assert stored[0].consumed_at is None
    direct = await AlRunnerAdapter(settings=settings, safety_gate=gate, binary="").execute(
        step, AdapterContext(plan=plan)
    )
    assert direct.success is False
    assert direct.disposition == ExecutionDisposition.NOT_RUN


def test_test_toolkit_contract_fails_closed() -> None:
    production = judge_test_toolkit(
        environment_type="Production",
        runner_codeunit=130450,
        isolation_known=True,
        bc_wave="2026-wave-2",
        exit_code=0,
        passed=1,
    )
    assert production["success"] is False
    non_isolating = judge_test_toolkit(
        environment_type="Sandbox",
        runner_codeunit=130451,
        isolation_known=True,
        bc_wave="2026-wave-2",
        exit_code=0,
        passed=1,
        allow_posting=False,
    )
    assert non_isolating["reason"] == "non_isolating_runner_refused"
    unknown = judge_test_toolkit(
        environment_type="Sandbox",
        runner_codeunit=130450,
        isolation_known=False,
        bc_wave=None,
        exit_code=0,
        passed=1,
    )
    assert unknown["reason"] == "isolation_unknown"
    skipped = judge_test_toolkit(
        environment_type="Sandbox",
        runner_codeunit=130450,
        isolation_known=True,
        bc_wave="2026-wave-2",
        exit_code=0,
        passed=3,
        skipped=1,
        use_al_runtests=True,
    )
    assert skipped["clean_pass"] is False
    assert skipped["engine_status"] == "not_run"
    clean = judge_test_toolkit(
        environment_type="Sandbox",
        runner_codeunit=130450,
        isolation_known=True,
        bc_wave="2026-wave-2",
        exit_code=0,
        passed=2,
        use_al_runtests=True,
    )
    assert clean["success"] is True
    assert clean["business_verification"] == "absent"


def test_persistent_browser_stays_off_without_a_stored_baseline() -> None:
    assert persistent_browser_allowed(stored_runs_with_phase_timings=0) is False


def test_investigator_cannot_approve_or_execute() -> None:
    investigator = Investigator()
    text = investigator.explain(status="unknown", error="bridge timeout", business_verification="absent")
    assert "unknown" in text
    assert not hasattr(investigator, "decide")
    assert not hasattr(investigator, "begin_write")
    assert not hasattr(investigator, "execute")


@pytest.mark.asyncio
async def test_delivery_batch_scenarios_are_refused_before_playwright(tmp_path) -> None:
    calls = {"n": 0}

    class Counting(BaseAdapter):
        adapter_type = AdapterType.PLAYWRIGHT

        async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
            calls["n"] += 1
            return AdapterResult(success=True, output={"mode": "planned"})

    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))
    step = TestPlanStep(
        id="inspect",
        name="inspect",
        scenario_id="purchase.delivery_batch.db_f_inspect",
        adapter=AdapterType.PLAYWRIGHT,
        operation=OperationKind.UI_ACTION,
        requires_approval=False,
        approved=True,
        params={"action": "open_purchase_order", "po_number": "26KPO0491"},
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={AdapterType.PLAYWRIGHT: Counting(safety_gate=gate)},
    )
    result = await engine.execute(plan)
    assert calls["n"] == 0
    assert result.status == RunStatus.NOT_RUN
    assert result.status != RunStatus.PASSED

    direct = await PlaywrightAdapter(settings=settings, safety_gate=gate).execute(
        step, AdapterContext(plan=plan)
    )
    assert direct.success is False
    assert direct.disposition == ExecutionDisposition.NOT_RUN
    assert calls["n"] == 0
