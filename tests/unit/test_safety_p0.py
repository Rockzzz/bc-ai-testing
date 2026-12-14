"""P0 safety tests — updated for P0.1 write_session / live type verifier."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock

import pytest

from bc_ai_testing.adapters.al_test.adapter import AlTestAdapter
from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter
from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
from bc_ai_testing.adapters.bc_api.client import BusinessCentralClient
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.approval_manager import ApprovalManager, operation_fingerprint
from bc_ai_testing.core.environment_guard import EnvironmentGuard, TargetIdentity
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate, WriteIntent
from bc_ai_testing.mcp_server.tools.registry import register_tools
from bc_ai_testing.models.approval import ApprovalStatus
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, OperationKind
from bc_ai_testing.storage.database import Database
from bc_ai_testing.storage.repository import TestRepository
from tests.conftest import TEST_COMPANY_ID, TEST_ENV_ID, TEST_TENANT, make_test_approval_decision


def _settings(**overrides: Any) -> Settings:
    base = dict(
        bc_tenant_id=TEST_TENANT,
        bc_environment_id=TEST_ENV_ID,
        bc_environment="Sandbox Display Name",
        bc_company_id=TEST_COMPANY_ID,
        bc_company_name="TEST CO",
        allowed_tenant_ids=[TEST_TENANT],
        allowed_environment_ids=[TEST_ENV_ID],
        allowed_company_ids=[TEST_COMPANY_ID],
        sandbox_environment_ids=[TEST_ENV_ID],
        allowed_api_hosts=["api.businesscentral.dynamics.com"],
        allowed_al_endpoint_hosts=["al-bridge.test.local"],
        test_allow_posting=False,
        require_live_environment_type=True,
        trusted_approval_channels=["interactive-cli", "desktop-ui", "test"],
        trusted_approval_sources=["interactive-human", "desktop-ui", "pytest"],
        approval_ttl_seconds=3600,
        bc_credential_service="bc-ai-testing",
    )
    base.update(overrides)
    return Settings(**base)


def _repo(tmp_path) -> TestRepository:
    return TestRepository(Database(tmp_path / "safe.db"))


def _verifier(mapping: dict[str, str] | None = None) -> StaticEnvironmentTypeVerifier:
    return StaticEnvironmentTypeVerifier(mapping or {TEST_ENV_ID: "Sandbox"})


def _plan_with_step(
    operation: OperationKind = OperationKind.CREATE,
    adapter: AdapterType = AdapterType.BC_API,
    params: dict | None = None,
    *,
    approved: bool = False,
) -> tuple[TestPlan, TestPlanStep]:
    step = TestPlanStep(
        id="step-1",
        name="mutating",
        adapter=adapter,
        operation=operation,
        requires_approval=True,
        approved=approved,
        params=params or {"path": "salesOrders", "body": {"customerNumber": "C1"}},
        order=0,
    )
    plan = TestPlan(
        title="t",
        objective="o",
        natural_language_request="r",
        steps=[step],
    )
    return plan, step


def _gate(settings: Settings, repo: TestRepository) -> tuple[SafetyGate, ApprovalManager]:
    from bc_ai_testing.core.approval_session import InteractiveSessionRegistry

    policy = PolicyEngine(settings)
    session_db = repo._db.path.parent / "interactive_sessions.db"  # noqa: SLF001
    approvals = ApprovalManager(
        repo,
        policy,
        settings,
        session_registry=InteractiveSessionRegistry(session_db),
        enable_test_harness=True,
    )
    verifier = _verifier({settings.bc_environment_id: "Sandbox"} if settings.bc_environment_id else {})
    if settings.bc_environment_id == "Production":
        verifier = _verifier({"Production": "Production"})
    gate = SafetyGate(
        settings=settings,
        policy=policy,
        environment_guard=EnvironmentGuard(settings, type_verifier=verifier),
        approvals=approvals,
        type_verifier=verifier,
    )
    return gate, approvals


def _human_approve(approvals: ApprovalManager, plan: TestPlan, step: TestPlanStep) -> None:
    approvals._repo.save_plan(plan)  # noqa: SLF001
    pending = approvals.prepare_plan_approvals(plan)
    assert pending, "expected pending approval for mutating step"
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    plan.steps[0].approved = True


def _api_url(path: str = "salesOrders") -> str:
    return (
        f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
        f"{TEST_ENV_ID}/api/v2.0/companies({TEST_COMPANY_ID})/{path}"
    )


def test_production_environment_rejected(tmp_path) -> None:
    settings = _settings(
        bc_environment_id="Production",
        bc_environment="Production",
        allowed_environment_ids=["Production"],
        sandbox_environment_ids=[],
    )
    guard = EnvironmentGuard(settings)
    target = TargetIdentity(
        tenant_id=TEST_TENANT,
        environment_id="Production",
        company_id=TEST_COMPANY_ID,
        environment_display_name="Production",
    )
    with pytest.raises(PermissionError, match="Production"):
        guard.assert_sandbox(target)


@pytest.mark.asyncio
async def test_unknown_environment_id_rejected(tmp_path) -> None:
    settings = _settings()
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step()
    _human_approve(approvals, plan, step)
    settings.bc_environment_id = "unknown-env"
    settings.allowed_environment_ids = [TEST_ENV_ID]
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_api_url(),
    )
    with pytest.raises(PermissionError, match="not allowlisted"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_unknown_company_id_rejected(tmp_path) -> None:
    settings = _settings(bc_company_id="not-allowlisted-company")
    gate, _approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(approved=True)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
    )
    with pytest.raises(PermissionError, match="Company ID"):
        await gate.assert_write_allowed(intent)


def test_sandbox_display_name_cannot_override_invalid_environment_id(tmp_path) -> None:
    settings = _settings(
        bc_environment_id="prod-looking-id",
        bc_environment="My Friendly Sandbox",
        allowed_environment_ids=["prod-looking-id"],
        sandbox_environment_ids=["some-other-sandbox-id"],
    )
    guard = EnvironmentGuard(settings)
    kind = guard.classify_environment("prod-looking-id", "My Friendly Sandbox")
    assert kind.value == "unknown"
    with pytest.raises(PermissionError, match="display name"):
        guard.assert_sandbox(
            TargetIdentity(
                tenant_id=TEST_TENANT,
                environment_id="prod-looking-id",
                company_id=TEST_COMPANY_ID,
                environment_display_name="My Friendly Sandbox",
            )
        )


@pytest.mark.asyncio
async def test_missing_sandbox_verification_blocks_writes(tmp_path) -> None:
    settings = _settings(sandbox_environment_ids=[])
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step()
    _human_approve(approvals, plan, step)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
    )
    with pytest.raises(PermissionError, match="SANDBOX_ENVIRONMENT_IDS|independently verified"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_test_allow_posting_false_blocks_posting(tmp_path) -> None:
    settings = _settings(test_allow_posting=False)
    gate, approvals = _gate(settings, _repo(tmp_path))
    plan, step = _plan_with_step(
        OperationKind.POST,
        params={"path": "salesOrders(1)", "action": "Microsoft.NAV.post"},
    )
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


def test_scenario_requires_approval_false_cannot_bypass(orchestrator: TestOrchestrator) -> None:
    plan = orchestrator.create_plan_from_request(
        "AL custom",
        scenario_ids=["manufacturing.prod_order.al_test"],
    )
    assert all(step.requires_approval for step in plan.steps)
    submission = orchestrator.submit_plan_for_approval(plan.id)
    assert submission["status"] == "awaiting_approval"
    assert submission["pending_approvals"]


def test_mcp_agents_cannot_approve(orchestrator: TestOrchestrator) -> None:
    plan = orchestrator.create_plan_from_request(
        "sales",
        scenario_ids=["sales.order.release"],
    )
    orchestrator.submit_plan_for_approval(plan.id)
    pending = orchestrator.list_pending_approvals(plan.id)
    assert pending

    class FakeMcp:
        def __init__(self) -> None:
            self.tools: dict[str, Any] = {}

        def tool(self):
            def decorator(fn):  # type: ignore[no-untyped-def]
                self.tools[fn.__name__] = fn
                return fn

            return decorator

    mcp = FakeMcp()
    register_tools(mcp, orchestrator)
    with pytest.raises(PermissionError, match="MCP agents cannot approve"):
        mcp.tools["decide_approval"](
            request_id=pending[0].id, approved=True, decided_by="human"
        )


def test_ai_decided_by_rejected_even_via_manager(tmp_path) -> None:
    settings = _settings()
    repo = _repo(tmp_path)
    _gate_obj, approvals = _gate(settings, repo)
    plan, step = _plan_with_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    from bc_ai_testing.models.approval import ApprovalDecision

    with pytest.raises(PermissionError, match="not trusted|Invalid interactive"):
        approvals.decide(
            ApprovalDecision(
                request_id=pending[0].id,
                approved=True,
                decided_by="gpt-agent",
                source_channel="cli",
                proof_token="forged",
            )
        )


@pytest.mark.asyncio
async def test_param_tamper_invalidates_approval(tmp_path) -> None:
    settings = _settings()
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_with_step()
    _human_approve(approvals, plan, step)
    step.params = {"path": "purchaseOrders", "body": {"vendorNumber": "V9"}}
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_api_url("purchaseOrders"),
    )
    with pytest.raises(PermissionError, match="fingerprint mismatch"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_absolute_url_in_scenario_params_rejected(tmp_path) -> None:
    settings = _settings()
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_with_step(params={"path": "https://evil.example/attack"})
    _human_approve(approvals, plan, step)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url="https://evil.example/attack",
    )
    with pytest.raises(PermissionError, match="Absolute URL|absolute|not on the allowed"):
        await gate.assert_write_allowed(intent)


def test_expired_approval_rejected(tmp_path) -> None:
    settings = _settings(approval_ttl_seconds=60)
    repo = _repo(tmp_path)
    _gate_obj, approvals = _gate(settings, repo)
    plan, step = _plan_with_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    req = pending[0]
    req.status = ApprovalStatus.APPROVED
    req.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    repo.save_approval(req)
    step.approved = True
    with pytest.raises(PermissionError, match="expired"):
        approvals.ensure_write_approved(plan, step)


@pytest.mark.asyncio
async def test_consumed_approval_cannot_replay(tmp_path) -> None:
    settings = _settings(test_allow_posting=True)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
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
    async with gate.write_session(intent):
        pass
    with pytest.raises(PermissionError, match="consumed|in-flight|approval"):
        await gate.assert_write_allowed(intent)


def test_absolute_urls_rejected_by_client() -> None:
    client = BusinessCentralClient(settings=_settings())
    with pytest.raises(PermissionError, match="Absolute URLs"):
        client.resolve_url("https://evil.example/bc")


def test_unapproved_host_rejected() -> None:
    guard = EnvironmentGuard(_settings())
    with pytest.raises(PermissionError, match="not on the allowed host"):
        guard.assert_api_host_allowed("https://evil.example/v2.0/x")


@pytest.mark.asyncio
async def test_all_adapters_pass_through_same_gate(tmp_path) -> None:
    settings = _settings(test_allow_posting=False)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)

    class RecordingClient(BusinessCentralClient):
        def __init__(self) -> None:
            super().__init__(settings=settings)
            self.called = False

        async def post(self, path: str, json_body: dict | None = None) -> dict:
            self.called = True
            return {"id": "x"}

    client = RecordingClient()
    bc = BcApiAdapter(client=client, safety_gate=gate)
    al = AlTestAdapter(settings=settings, endpoint="https://evil.example/al", safety_gate=gate)
    pw = PlaywrightAdapter(settings=settings, safety_gate=gate)

    plan, step = _plan_with_step(OperationKind.CREATE)
    ctx = AdapterContext(plan=plan)
    bc_result = await bc.execute(step, ctx)
    assert bc_result.success is False
    assert client.called is False

    al_step = TestPlanStep(
        id="al-1",
        name="al",
        adapter=AdapterType.AL_TEST,
        operation=OperationKind.CUSTOM,
        requires_approval=True,
        approved=False,
        params={"codeunit": 50100, "endpoint": "https://evil.example/al"},
    )
    al_plan = TestPlan(title="a", objective="o", natural_language_request="r", steps=[al_step])
    al_result = await al.execute(al_step, AdapterContext(plan=al_plan))
    assert al_result.success is False

    pw_step = TestPlanStep(
        id="pw-1",
        name="pw",
        adapter=AdapterType.PLAYWRIGHT,
        operation=OperationKind.UI_ACTION,
        requires_approval=True,
        approved=False,
        params={
            "url": "https://businesscentral.dynamics.com/t/Sandbox?company=TEST%20CO",
            "actions": [{"type": "click", "selector": "button"}],
        },
    )
    pw_plan = TestPlan(title="p", objective="o", natural_language_request="r", steps=[pw_step])
    pw_result = await pw.execute(pw_step, AdapterContext(plan=pw_plan))
    assert pw_result.success is False


@pytest.mark.asyncio
async def test_readonly_query_still_allowed_without_human_approval(
    orchestrator: TestOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = orchestrator.create_plan_from_request(
        "gl",
        scenario_ids=["finance.gl.entries.query"],
    )
    assert plan.steps[0].operation == OperationKind.QUERY
    assert plan.steps[0].requires_approval is False
    submission = orchestrator.submit_plan_for_approval(plan.id)
    assert submission["status"] == "approved"

    async def fake_get(self, path: str, **kwargs: Any) -> dict:
        return {"value": [{"entryNumber": 1}]}

    monkeypatch.setattr(BusinessCentralClient, "get", fake_get)
    monkeypatch.setattr(BusinessCentralClient, "get_token", AsyncMock(return_value="tok"))

    run = await orchestrator.execute_plan(plan.id)
    assert run.status.value == "passed"


def test_fingerprint_binds_tenant_env_company() -> None:
    a = operation_fingerprint(
        operation="create",
        adapter="bc_api",
        params={"path": "x"},
        tenant_id="t1",
        environment_id="e1",
        company_id="c1",
    )
    b = operation_fingerprint(
        operation="create",
        adapter="bc_api",
        params={"path": "x"},
        tenant_id="t1",
        environment_id="e1",
        company_id="c2",
    )
    assert a != b


@pytest.mark.asyncio
async def test_adapter_without_gate_cannot_write() -> None:
    class Bare(BaseAdapter):
        adapter_type = AdapterType.BC_API

        async def execute(self, step, context):
            async with self._write_session(self._build_intent(step, context, step.params)):
                return AdapterResult(success=True)

    adapter = Bare()
    plan, step = _plan_with_step(approved=True)
    with pytest.raises(PermissionError, match="no safety gate"):
        await adapter.execute(step, AdapterContext(plan=plan))
