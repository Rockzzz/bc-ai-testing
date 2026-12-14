"""P0.1 adversarial verification — interactive approval, live type, permits, recovery."""

from __future__ import annotations

import io
from typing import Any
from unittest.mock import AsyncMock

import pytest

from bc_ai_testing.adapters.al_test.adapter import AlTestAdapter
from bc_ai_testing.adapters.base import AdapterContext
from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
from bc_ai_testing.adapters.bc_api.client import BusinessCentralClient
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.environment_guard import EnvironmentGuard, TargetIdentity
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.core.interactive_approval import (
    InteractiveApprovalSession,
    build_proof_for_session,
    challenge_phrase,
    require_interactive_tty,
)
from bc_ai_testing.core.outcome_oracle import (
    OperationOutcome,
    OutcomeVerification,
    StaticOutcomeOracle,
)
from bc_ai_testing.core.write_failures import WriteFailureKind, WriteTransportError
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate, WriteIntent
from bc_ai_testing.models.approval import ApprovalDecision, ApprovalStatus
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, OperationKind
from bc_ai_testing.storage.database import Database
from bc_ai_testing.storage.repository import TestRepository
from tests.conftest import (
    TEST_COMPANY_ID,
    TEST_ENV_ID,
    TEST_GATE_SECRET,
    TEST_TENANT,
    make_test_approval_decision,
)


def _settings(tmp_path=None, **overrides: Any) -> Settings:
    base = dict(
        data_dir=(tmp_path / "data") if tmp_path is not None else None,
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
        require_live_environment_type=True,  # production-like default for these tests
        trusted_approval_channels=["interactive-cli", "desktop-ui"],
        trusted_approval_sources=["interactive-human", "desktop-ui", "pytest"],
        approval_ttl_seconds=3600,
        bc_credential_service="bc-ai-testing",
    )
    if base["data_dir"] is None:
        base.pop("data_dir")
    base.update(overrides)
    return Settings(**base)


def _repo(tmp_path) -> TestRepository:
    return TestRepository(Database(tmp_path / "p01.db"))


def _gate(
    settings: Settings,
    repo: TestRepository,
    mapping: dict[str, str] | None = None,
) -> tuple[SafetyGate, ApprovalManager]:
    from bc_ai_testing.core.approval_session import InteractiveSessionRegistry

    policy = PolicyEngine(settings)
    session_db = settings.data_dir / "interactive_sessions.db"
    approvals = ApprovalManager(
        repo,
        policy,
        settings,
        session_registry=InteractiveSessionRegistry(session_db),
        enable_test_harness=True,
    )
    verifier = StaticEnvironmentTypeVerifier(mapping or {TEST_ENV_ID: "Sandbox"})
    gate = SafetyGate(
        settings=settings,
        policy=policy,
        environment_guard=EnvironmentGuard(settings, type_verifier=verifier),
        approvals=approvals,
        type_verifier=verifier,
    )
    return gate, approvals


def _plan_step(
    operation: OperationKind = OperationKind.CREATE,
    params: dict | None = None,
) -> tuple[TestPlan, TestPlanStep]:
    step = TestPlanStep(
        id="s1",
        name="mut",
        adapter=AdapterType.BC_API,
        operation=operation,
        requires_approval=True,
        approved=False,
        params=params or {"path": "salesOrders", "body": {"customerNumber": "C1"}},
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    return plan, step


# ---------------------------------------------------------------------------
# 1. AI cannot spoof human CLI approval
# ---------------------------------------------------------------------------


def test_non_tty_approval_rejected() -> None:
    with pytest.raises(PermissionError, match="interactive terminal"):
        require_interactive_tty(stdin=io.StringIO("x"), stdout=io.StringIO())


def test_bare_cli_user_channel_rejected(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _gate_obj, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    with pytest.raises(PermissionError, match="not trusted|identity proof"):
        approvals.decide(
            ApprovalDecision(
                request_id=pending[0].id,
                approved=True,
                decided_by="cli-user",
                source_channel="cli",
                proof_token="anything",
            )
        )


def test_forged_proof_token_rejected(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _gate_obj, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    with pytest.raises(PermissionError, match="registered interactive|Invalid interactive"):
        approvals.decide(
            ApprovalDecision(
                request_id=pending[0].id,
                approved=True,
                decided_by="interactive-human",
                source_channel="interactive-cli",
                session_id="nonexistent",
                proof_token="deadbeef",
            )
        )


def test_interactive_session_builds_valid_proof(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _gate_obj, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    request = pending[0]

    class TtyIO(io.StringIO):
        def isatty(self) -> bool:  # noqa: A003
            return True

    # Phrase is known only after the session is registered; capture via side channel.
    captured: dict[str, str] = {}

    def _input(prompt: str) -> str:
        # Session already created inside build_decision before input is called.
        # Re-read latest session for this request from registry.
        # InteractiveApprovalSession writes phrase into the prompt itself.
        # Extract from prompt: Type exactly "APPROVE ..." to confirm:
        start = prompt.find('"')
        end = prompt.rfind('"')
        phrase = prompt[start + 1 : end]
        captured["phrase"] = phrase
        return phrase

    session = InteractiveApprovalSession(
        registry=approvals.sessions,
        settings=settings,
        stdin=TtyIO(),
        stdout=TtyIO(),
        getpass_fn=lambda _prompt: TEST_GATE_SECRET,
        input_fn=_input,
    )
    decision = session.build_decision(request, approved=True)
    assert decision.source_channel == "interactive-cli"
    assert decision.session_id
    assert decision.proof_token
    record = approvals.sessions.get(decision.session_id)
    assert record is not None
    assert decision.proof_token == build_proof_for_session(
        record, TEST_GATE_SECRET, approved=True
    )
    result = approvals.decide(decision)
    assert result.status == ApprovalStatus.APPROVED


def test_wrong_gate_secret_rejected(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _gate_obj, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    request = pending[0]

    class TtyIO(io.StringIO):
        def isatty(self) -> bool:
            return True

    session = InteractiveApprovalSession(
        registry=approvals.sessions,
        settings=settings,
        stdin=TtyIO(),
        stdout=TtyIO(),
        getpass_fn=lambda _p: "wrong-secret",
        input_fn=lambda _p: "APPROVE ignore",
    )
    with pytest.raises(PermissionError, match="secret mismatch"):
        session.build_decision(request, approved=True)


# ---------------------------------------------------------------------------
# 2. Live Microsoft environment-type verification
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_production_type_blocks_even_if_allowlisted(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        trusted_approval_channels=["interactive-cli", "desktop-ui", "test"],
    )
    # Allowlisted locally BUT Microsoft says Production
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo, mapping={TEST_ENV_ID: "Production"})
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    step.approved = True
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=(
            f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
            f"{TEST_ENV_ID}/api/v2.0/companies({TEST_COMPANY_ID})/salesOrders"
        ),
    )
    with pytest.raises(PermissionError, match="Production environment rejected by Microsoft"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_missing_live_verifier_blocks_when_required(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        trusted_approval_channels=["test"],
        require_live_environment_type=True,
    )
    policy = PolicyEngine(settings)
    approvals = ApprovalManager(
        _repo(tmp_path), policy, settings, enable_test_harness=True
    )
    gate = SafetyGate(
        settings=settings,
        policy=policy,
        environment_guard=EnvironmentGuard(settings, type_verifier=None),
        approvals=approvals,
        type_verifier=None,
    )
    plan, step = _plan_step()
    approvals._repo.save_plan(plan)  # noqa: SLF001
    pending = approvals.prepare_plan_approvals(plan)
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    step.approved = True
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
    )
    with pytest.raises(PermissionError, match="live environment-type verifier"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_live_sandbox_type_allows_when_all_else_passes(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        trusted_approval_channels=["test"],
        test_allow_posting=False,
    )
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo, mapping={TEST_ENV_ID: "Sandbox"})
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    step.approved = True
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=(
            f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
            f"{TEST_ENV_ID}/api/v2.0/companies({TEST_COMPANY_ID})/salesOrders"
        ),
    )
    await gate.assert_write_allowed(intent)


# ---------------------------------------------------------------------------
# 3. Direct BusinessCentralClient cannot bypass gate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_direct_client_post_without_permit_blocked() -> None:
    client = BusinessCentralClient(settings=_settings())
    with pytest.raises(PermissionError, match="write permit"):
        await client.post("salesOrders", json_body={"customerNumber": "C1"})


@pytest.mark.asyncio
async def test_direct_client_get_allowed_without_permit() -> None:
    """GET must not require a mutating write permit."""
    from bc_ai_testing.core.write_permit import require_mutating_permit

    require_mutating_permit("GET")  # must not raise
    with pytest.raises(PermissionError, match="write permit"):
        require_mutating_permit("POST")


# ---------------------------------------------------------------------------
# 4. In-flight approval recovery after simulated failures
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_interrupt_leaves_in_flight_and_blocks_retry(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        trusted_approval_channels=["test"],
    )
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    step.approved = True
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=(
            f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
            f"{TEST_ENV_ID}/api/v2.0/companies({TEST_COMPANY_ID})/salesOrders"
        ),
    )
    with pytest.raises(RuntimeError, match="connection dropped"):
        async with gate.write_session(intent):
            raise RuntimeError("connection dropped mid-write")

    stored = approvals.find_step_approval(plan, step)
    assert stored is not None
    assert stored.status == ApprovalStatus.IN_FLIGHT

    with pytest.raises(PermissionError, match="in-flight"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_clear_failure_releases_approval_for_retry(tmp_path) -> None:
    """Only typed CONNECTION_NOT_ESTABLISHED may auto-release (P0.2 C3)."""
    settings = _settings(
        tmp_path,
        trusted_approval_channels=["test"],
    )
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    step.approved = True
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=(
            f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
            f"{TEST_ENV_ID}/api/v2.0/companies({TEST_COMPANY_ID})/salesOrders"
        ),
    )
    with pytest.raises(WriteTransportError):
        async with gate.write_session(intent):
            raise WriteTransportError(
                WriteFailureKind.CONNECTION_NOT_ESTABLISHED,
                "TLS handshake failed before request bytes left the process",
            )

    stored = approvals.find_step_approval(plan, step)
    assert stored is not None
    assert stored.status == ApprovalStatus.APPROVED
    await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_human_can_resolve_in_flight_as_consumed(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        trusted_approval_channels=["test"],
    )
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    step.approved = True
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=(
            f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
            f"{TEST_ENV_ID}/api/v2.0/companies({TEST_COMPANY_ID})/salesOrders"
        ),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("boom")
    req = approvals.find_step_approval(plan, step)
    assert req and req.status == ApprovalStatus.IN_FLIGHT
    approvals.set_outcome_oracle(
        StaticOutcomeOracle(
            OutcomeVerification(
                outcome=OperationOutcome.CONFIRMED_EXECUTED,
                evidence={"record_id": "SO-1"},
                message="fake oracle confirmed sales order exists",
            )
        )
    )
    resolved = await approvals.resolve_in_flight(
        req.id,
        plan=plan,
        step=step,
        mark_consumed=True,
        decided_by="pytest",
        reason="oracle confirmed posted",
    )
    assert resolved.status == ApprovalStatus.CONSUMED


# ---------------------------------------------------------------------------
# 5. Adversarial checks across all three adapters
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adversarial_adapters_reject_unapproved_writes(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        trusted_approval_channels=["test"],
    )
    repo = _repo(tmp_path)
    gate, _approvals = _gate(settings, repo)

    class BoomClient(BusinessCentralClient):
        def __init__(self) -> None:
            super().__init__(settings=settings)
            self.posts = 0

        async def post(self, path: str, json_body: dict | None = None) -> dict:
            self.posts += 1
            return {"id": "should-not-happen"}

    client = BoomClient()
    bc = BcApiAdapter(client=client, safety_gate=gate)
    al = AlTestAdapter(
        settings=settings,
        endpoint="https://al-bridge.test.local/run",
        safety_gate=gate,
    )
    pw = PlaywrightAdapter(settings=settings, safety_gate=gate)

    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[])
    steps = [
        TestPlanStep(
            id="bc",
            name="bc",
            adapter=AdapterType.BC_API,
            operation=OperationKind.CREATE,
            requires_approval=True,
            approved=False,
            params={"path": "salesOrders", "body": {}},
        ),
        TestPlanStep(
            id="al",
            name="al",
            adapter=AdapterType.AL_TEST,
            operation=OperationKind.CUSTOM,
            requires_approval=True,
            approved=False,
            params={"codeunit": 1, "endpoint": "https://al-bridge.test.local/run"},
        ),
        TestPlanStep(
            id="pw",
            name="pw",
            adapter=AdapterType.PLAYWRIGHT,
            operation=OperationKind.UI_ACTION,
            requires_approval=True,
            approved=False,
            params={
                "url": f"https://businesscentral.dynamics.com/{TEST_TENANT}/{TEST_ENV_ID}?company=TEST%20CO",
                "actions": [{"type": "click", "selector": "#x"}],
            },
        ),
    ]
    plan.steps = steps
    ctx = AdapterContext(plan=plan)

    bc_res = await bc.execute(steps[0], ctx)
    al_res = await al.execute(steps[1], ctx)
    pw_res = await pw.execute(steps[2], ctx)
    assert bc_res.success is False
    assert al_res.success is False
    assert pw_res.success is False
    assert client.posts == 0


def test_posting_remains_disabled_by_default() -> None:
    assert _settings().test_allow_posting is False
