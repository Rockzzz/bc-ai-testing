"""Phase 0 regressions: no planned AL pass, separate risk gates, Playwright timings."""

from __future__ import annotations

import sys
import types

import pytest

from bc_ai_testing.adapters.al_test.adapter import AlTestAdapter
from bc_ai_testing.adapters.base import (
    AdapterContext,
    AdapterResult,
    BaseAdapter,
    ExecutionDisposition,
)
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.execution_engine import ExecutionEngine
from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.core.policy_engine import POSTING_OPS, OperationRisk, PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate, WriteIntent
from bc_ai_testing.core.sandbox_discovery import SandboxDiscoveryService
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.models.approval import ApprovalStatus
from bc_ai_testing.models.discovery import DiscoveryStatus
from bc_ai_testing.models.execution import StepResultStatus
from bc_ai_testing.models.execution import TestRunStatus as RunStatus
from bc_ai_testing.models.plan import PlanStatus, TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import (
    AdapterType,
    AssertionOperator,
    AssertionSpec,
    OperationKind,
)
from tests.conftest import TEST_ENV_ID, make_test_approval_decision
from tests.unit.test_safety_p0 import _api_url, _gate, _human_approve, _plan_with_step, _repo, _settings


def test_closed_switches_default_false() -> None:
    assert Settings.model_fields["test_allow_posting"].default is False
    assert Settings.model_fields["test_allow_irreversible"].default is False
    assert Settings.model_fields["test_allow_destructive"].default is False


def test_operation_risk_classes_stay_separate() -> None:
    policy = PolicyEngine(Settings(approval_mode="require"))
    assert policy.operation_risk(OperationKind.CREATE) == OperationRisk.STATE_CHANGE
    assert policy.operation_risk(OperationKind.RELEASE) == OperationRisk.IRREVERSIBLE
    assert policy.operation_risk(OperationKind.POST) == OperationRisk.POSTING
    assert policy.operation_risk(OperationKind.INVOICE) == OperationRisk.POSTING
    assert policy.operation_risk(OperationKind.RECEIVE) == OperationRisk.POSTING
    assert policy.operation_risk(OperationKind.SHIP) == OperationRisk.POSTING
    assert policy.operation_risk(OperationKind.DELETE) == OperationRisk.DESTRUCTIVE
    assert policy.risk_level(OperationKind.DELETE) == "critical"
    assert OperationKind.DELETE not in POSTING_OPS
    assert policy.risk_level(OperationKind.CREATE) == "medium"
    assert policy.risk_level(OperationKind.RELEASE) == "high"
    assert policy.risk_level(OperationKind.POST) == "critical"
    assert policy.requires_approval(OperationKind.RELEASE, explicit=False) is True
    assert policy.requires_approval(OperationKind.POST, explicit=False) is True
    screenshot = {"actions": [{"type": "screenshot"}]}
    assert policy.operation_risk(OperationKind.UI_ACTION, screenshot) == OperationRisk.READONLY


@pytest.mark.asyncio
async def test_release_is_blocked_without_opening_posting(tmp_path) -> None:
    settings = _settings(test_allow_posting=False, test_allow_irreversible=False)
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(OperationKind.RELEASE, params={"path": "salesOrders(1)/Microsoft.NAV.release"})
    _human_approve(approvals, plan, step)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.RELEASE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_api_url("salesOrders(1)/Microsoft.NAV.release"),
    )
    with pytest.raises(PermissionError, match="TEST_ALLOW_IRREVERSIBLE"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_posting_flag_does_not_allow_release(tmp_path) -> None:
    settings = _settings(test_allow_posting=True, test_allow_irreversible=False)
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(OperationKind.RELEASE)
    _human_approve(approvals, plan, step)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.RELEASE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_api_url(),
    )
    with pytest.raises(PermissionError, match="TEST_ALLOW_IRREVERSIBLE"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_irreversible_flag_does_not_allow_posting(tmp_path) -> None:
    settings = _settings(test_allow_posting=False, test_allow_irreversible=True)
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(OperationKind.POST)
    _human_approve(approvals, plan, step)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.POST,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_api_url(),
    )
    with pytest.raises(PermissionError, match="TEST_ALLOW_POSTING"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_state_change_still_allowed_when_both_switches_are_false(tmp_path) -> None:
    settings = _settings(test_allow_posting=False, test_allow_irreversible=False)
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(OperationKind.CREATE)
    _human_approve(approvals, plan, step)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_api_url(),
    )
    await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_al_adapter_without_endpoint_is_not_a_pass_and_does_not_consume_permit(tmp_path) -> None:
    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(
        OperationKind.CUSTOM,
        AdapterType.AL_TEST,
        params={"codeunit": 50100, "method": "TestProductionOrderCreate"},
    )
    _human_approve(approvals, plan, step)
    adapter = AlTestAdapter(settings=settings, endpoint=None, safety_gate=gate)

    result = await adapter.execute(step, AdapterContext(plan=plan))

    assert result.success is False
    assert result.disposition == ExecutionDisposition.NOT_RUN
    assert result.output.get("executed") is False
    assert result.output.get("execution") == "not_run"
    assert result.output.get("mode") != "planned"
    stored = approvals._repo.list_approvals_for_plan(plan.id)  # noqa: SLF001
    assert stored
    assert stored[0].status == ApprovalStatus.APPROVED
    assert stored[0].consumed_at is None


@pytest.mark.asyncio
async def test_planned_success_cannot_complete_a_run(tmp_path) -> None:
    class PlannedPass(BaseAdapter):
        adapter_type = AdapterType.AL_TEST

        async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
            return AdapterResult(
                success=True,
                output={"mode": "planned"},
                disposition=ExecutionDisposition.EXECUTED,
            )

    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))
    step = TestPlanStep(
        id="planned",
        name="planned al",
        adapter=AdapterType.AL_TEST,
        operation=OperationKind.QUERY,
        requires_approval=False,
        approved=True,
        assertions=[
            AssertionSpec(name="mode exists", path="mode", operator=AssertionOperator.EXISTS)
        ],
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    engine = ExecutionEngine(
        approval_manager=approvals,
        safety_gate=gate,
        settings=settings,
        adapters={AdapterType.AL_TEST: PlannedPass(safety_gate=gate)},
    )

    result = await engine.execute(plan)

    assert result.status == RunStatus.NOT_RUN
    assert result.steps[0].status == StepResultStatus.NOT_RUN
    assert result.steps[0].assertion_results == []
    assert result.status != RunStatus.PASSED


@pytest.mark.asyncio
async def test_manufacturing_scenario_does_not_pass_without_an_al_run(
    orchestrator: TestOrchestrator,
) -> None:
    plan = orchestrator.create_plan_from_request(
        "production order",
        scenario_ids=["manufacturing.prod_order.al_test"],
    )
    orchestrator.submit_plan_for_approval(plan.id)
    for request in orchestrator.list_pending_approvals(plan.id):
        orchestrator.decide_approval(
            make_test_approval_decision(request.id, approvals=orchestrator.approvals)
        )

    run = await orchestrator.execute_plan(plan.id)

    assert run.status == RunStatus.NOT_RUN
    assert run.status != RunStatus.PASSED
    assert orchestrator.get_plan(plan.id).status != PlanStatus.COMPLETED
    assert run.step_results[0].status == StepResultStatus.NOT_RUN
    assert run.step_results[0].assertion_results == []
    assert run.step_results[0].output.get("mode") != "planned"
    assert run.step_results[0].output.get("executed") is False
    approvals = orchestrator.repository.list_approvals_for_plan(plan.id)
    assert approvals
    assert all(item.status == ApprovalStatus.APPROVED for item in approvals)


@pytest.mark.asyncio
async def test_irreversible_switch_blocks_discovery() -> None:
    settings = _settings(test_allow_posting=False, test_allow_irreversible=True)
    service = SandboxDiscoveryService(
        settings=settings,
        type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
    )
    report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert any("TEST_ALLOW_IRREVERSIBLE" in error for error in report.errors)


@pytest.mark.asyncio
async def test_playwright_timings_stay_inside_each_step_launch(tmp_path, monkeypatch) -> None:
    launches: list[dict] = []

    class FakePage:
        def __init__(self) -> None:
            self.url = "https://businesscentral.dynamics.com/test"

        async def goto(self, url: str, wait_until: str = "domcontentloaded") -> None:
            self.url = url

        async def screenshot(self, path: str) -> None:
            return None

    class FakeBrowser:
        async def new_page(self, **kwargs) -> FakePage:
            return FakePage()

        async def close(self) -> None:
            return None

    class FakeChromium:
        async def launch(self, **kwargs) -> FakeBrowser:
            launches.append(dict(kwargs))
            return FakeBrowser()

    class FakePlaywright:
        def __init__(self) -> None:
            self.chromium = FakeChromium()

        async def __aenter__(self) -> FakePlaywright:
            return self

        async def __aexit__(self, *args) -> None:
            return None

    module = types.ModuleType("playwright.async_api")
    module.async_playwright = lambda: FakePlaywright()
    package = types.ModuleType("playwright")
    package.async_api = module
    monkeypatch.setitem(sys.modules, "playwright", package)
    monkeypatch.setitem(sys.modules, "playwright.async_api", module)

    settings = _settings(data_dir=tmp_path / "data", bc_playwright_headless=True)
    adapter = PlaywrightAdapter(settings=settings, safety_gate=SafetyGate(settings=settings))
    step = TestPlanStep(
        id="ui",
        name="screenshot",
        adapter=AdapterType.PLAYWRIGHT,
        operation=OperationKind.UI_ACTION,
        requires_approval=False,
        params={
            "url": "https://businesscentral.dynamics.com/test",
            "actions": [{"type": "screenshot"}],
        },
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])

    first = await adapter.execute(step, AdapterContext(plan=plan))
    second = await adapter.execute(step, AdapterContext(plan=plan))

    assert first.success is True
    assert second.success is True
    assert len(launches) == 2
    assert all(set(item) == {"headless"} for item in launches)
    for result in (first, second):
        timings = result.phase_timings_ms
        for key in (
            "browser_launch_ms",
            "new_page_ms",
            "goto_ms",
            "actions_ms",
            "screenshot_ms",
            "browser_close_ms",
        ):
            assert key in timings
            assert timings[key] >= 0
        assert "browser_auth_ms" not in timings
        assert result.output["action_results"][0]["duration_ms"] >= 0
        assert "storage_state" not in result.output
