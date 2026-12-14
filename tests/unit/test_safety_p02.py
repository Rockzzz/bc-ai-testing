"""P0.2 adversarial acceptance — session-bound approval, outcome oracle, typed failures."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.approval_session import InteractiveSessionRegistry, compute_session_proof
from bc_ai_testing.core.environment_guard import EnvironmentGuard
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.core.interactive_approval import build_proof_for_session
from bc_ai_testing.core.outcome_oracle import (
    OperationOutcome,
    OutcomeVerification,
    StaticOutcomeOracle,
    UnavailableOutcomeOracle,
)
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate, WriteIntent
from bc_ai_testing.core.write_failures import WriteFailureKind, WriteTransportError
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


def _settings(tmp_path, **overrides: Any) -> Settings:
    base = dict(
        data_dir=tmp_path / "data",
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
        test_allow_posting=False,
        require_live_environment_type=True,
        trusted_approval_channels=["interactive-cli", "desktop-ui", "test"],
        approval_ttl_seconds=3600,
        bc_credential_service="bc-ai-testing",
    )
    base.update(overrides)
    return Settings(**base)


def _repo(tmp_path) -> TestRepository:
    return TestRepository(Database(tmp_path / "p02.db"))


def _gate(settings: Settings, repo: TestRepository) -> tuple[SafetyGate, ApprovalManager]:
    policy = PolicyEngine(settings)
    sessions = InteractiveSessionRegistry(settings.data_dir / "interactive_sessions.db")
    approvals = ApprovalManager(repo, policy, settings, session_registry=sessions, enable_test_harness=True)
    verifier = StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"})
    gate = SafetyGate(
        settings=settings,
        policy=policy,
        environment_guard=EnvironmentGuard(settings, type_verifier=verifier),
        approvals=approvals,
        type_verifier=verifier,
    )
    return gate, approvals


def _plan_step() -> tuple[TestPlan, TestPlanStep]:
    step = TestPlanStep(
        id="s1",
        name="mut",
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        requires_approval=True,
        approved=False,
        params={"path": "salesOrders", "body": {"customerNumber": "C1"}},
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    return plan, step


def _url() -> str:
    return (
        f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
        f"{TEST_ENV_ID}/api/v2.0/companies({TEST_COMPANY_ID})/salesOrders"
    )


def _legacy_hmac(request_id: str, approved: bool, secret: str) -> str:
    """P0.1-style HMAC without session nonce — must be rejected under P0.2."""
    material = json.dumps(
        {"request_id": request_id, "approved": approved},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hmac.new(secret.encode(), material.encode(), hashlib.sha256).hexdigest()


def _approve(approvals: ApprovalManager, plan: TestPlan) -> Any:
    repo = approvals._repo  # noqa: SLF001
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    assert pending
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    plan.steps[0].approved = True
    return pending[0]


# ---------------------------------------------------------------------------
# C1 — session-bound human approval
# ---------------------------------------------------------------------------


def test_valid_hmac_without_registered_session_rejected(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _gate_obj, approvals = _gate(settings, repo)
    plan, _step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    req = pending[0]
    forged = _legacy_hmac(req.id, True, TEST_GATE_SECRET)
    with pytest.raises(PermissionError, match="registered interactive session"):
        approvals.decide(
            ApprovalDecision(
                request_id=req.id,
                approved=True,
                decided_by="interactive-human",
                source_channel="interactive-cli",
                session_id="",
                proof_token=forged,
            )
        )


def test_valid_proof_cannot_be_reused(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _g, approvals = _gate(settings, repo)
    plan, _step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    decision = approvals.build_test_decision(pending[0].id, approved=True)
    first = approvals.decide(decision)
    assert first.status == ApprovalStatus.APPROVED

    # Reset to pending to attempt replay of the same proof
    pending[0].status = ApprovalStatus.PENDING
    pending[0].decided_at = None
    repo.save_approval(pending[0])
    with pytest.raises(PermissionError, match="already consumed|could not be consumed"):
        approvals.decide(decision)


def test_proof_for_one_operation_cannot_approve_another(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _g, approvals = _gate(settings, repo)
    plan_a, step_a = _plan_step()
    plan_b, step_b = _plan_step()
    step_b.id = "s2"
    step_b.params = {"path": "salesOrders", "body": {"customerNumber": "C2"}}
    plan_b.steps = [step_b]
    repo.save_plan(plan_a)
    repo.save_plan(plan_b)
    pending_a = approvals.prepare_plan_approvals(plan_a)
    pending_b = approvals.prepare_plan_approvals(plan_b)
    decision_a = approvals.build_test_decision(pending_a[0].id, approved=True)
    # Attempt to apply A's session proof to B
    cross = ApprovalDecision(
        request_id=pending_b[0].id,
        approved=True,
        session_id=decision_a.session_id,
        proof_token=decision_a.proof_token,
        decided_by="pytest",
        source_channel="test",
    )
    with pytest.raises(PermissionError, match="mismatch|request_id"):
        approvals.decide(cross)


def test_expired_session_cannot_approve(tmp_path) -> None:
    settings = _settings(tmp_path, approval_ttl_seconds=60)
    repo = _repo(tmp_path)
    _g, approvals = _gate(settings, repo)
    plan, _step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    req = pending[0]
    record = approvals.sessions.create_session(req, approved_intent=True, ttl_seconds=60)
    # Force expiry in DB
    expired_at = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    with approvals.sessions._connect() as conn:  # noqa: SLF001
        conn.execute(
            "UPDATE interactive_approval_sessions SET expires_at = ? WHERE session_id = ?",
            (expired_at, record.session_id),
        )
        conn.commit()
    stale = approvals.sessions.get(record.session_id)
    assert stale is not None and stale.is_expired
    proof = build_proof_for_session(stale, TEST_GATE_SECRET, approved=True)
    with pytest.raises(PermissionError, match="expired"):
        approvals.decide(
            ApprovalDecision(
                request_id=req.id,
                approved=True,
                session_id=stale.session_id,
                proof_token=proof,
                decided_by="pytest",
                source_channel="test",
            )
        )


def test_source_channel_and_decided_by_are_not_identity_proof(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _g, approvals = _gate(settings, repo)
    plan, _step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    with pytest.raises(PermissionError, match="registered interactive session|identity"):
        approvals.decide(
            ApprovalDecision(
                request_id=pending[0].id,
                approved=True,
                decided_by="interactive-human",
                source_channel="interactive-cli",
                session_id="",
                proof_token="",
            )
        )


# ---------------------------------------------------------------------------
# C2 — outcome-oracle IN_FLIGHT resolution
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_uncertain_write_cannot_release_without_oracle(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("connection dropped mid-write")
    req = approvals.find_step_approval(plan, step)
    assert req and req.status == ApprovalStatus.IN_FLIGHT
    approvals.set_outcome_oracle(UnavailableOutcomeOracle())
    with pytest.raises(PermissionError, match="outcome oracle|UNKNOWN"):
        await approvals.resolve_in_flight(
            req.id,
            plan=plan,
            step=step,
            mark_consumed=False,
        )


@pytest.mark.asyncio
async def test_confirmed_successful_write_becomes_consumed(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("timeout after send")
    req = approvals.find_step_approval(plan, step)
    assert req and req.status == ApprovalStatus.IN_FLIGHT
    approvals.set_outcome_oracle(
        StaticOutcomeOracle(
            OutcomeVerification(
                outcome=OperationOutcome.CONFIRMED_EXECUTED,
                evidence={"id": "SO-99"},
                message="record exists",
            )
        )
    )
    resolved = await approvals.resolve_in_flight(req.id, plan=plan, step=step)
    assert resolved.status == ApprovalStatus.CONSUMED


@pytest.mark.asyncio
async def test_confirmed_absent_write_released_through_approved_process(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("uncertain")
    req = approvals.find_step_approval(plan, step)
    assert req and req.status == ApprovalStatus.IN_FLIGHT

    # Human assertion alone is insufficient even with ABSENT oracle pending session
    approvals.set_outcome_oracle(
        StaticOutcomeOracle(
            OutcomeVerification(
                outcome=OperationOutcome.CONFIRMED_ABSENT,
                evidence={"query": "empty"},
                message="no matching record",
            )
        )
    )
    with pytest.raises(PermissionError, match="interactive release"):
        await approvals.resolve_in_flight(
            req.id,
            plan=plan,
            step=step,
            mark_consumed=False,
        )

    release = approvals.build_test_decision(req.id, approved=True)
    resolved = await approvals.resolve_in_flight(
        req.id,
        plan=plan,
        step=step,
        mark_consumed=False,
        human_release_session_id=release.session_id,
        human_release_proof=release.proof_token,
        decided_by="pytest",
    )
    assert resolved.status == ApprovalStatus.APPROVED


@pytest.mark.asyncio
async def test_ambiguous_oracle_leaves_in_flight(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("ambiguous")
    req = approvals.find_step_approval(plan, step)
    approvals.set_outcome_oracle(
        StaticOutcomeOracle(
            OutcomeVerification(
                outcome=OperationOutcome.UNKNOWN,
                evidence={"error": "timeout talking to fake oracle"},
                message="oracle unavailable",
            )
        )
    )
    still = await approvals.resolve_in_flight(req.id, plan=plan, step=step)
    assert still.status == ApprovalStatus.IN_FLIGHT


# ---------------------------------------------------------------------------
# C3 — typed failure categories
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_valueerror_after_possible_write_does_not_release(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(ValueError):
        async with gate.write_session(intent):
            raise ValueError("bad response payload after BC write")
    stored = approvals.find_step_approval(plan, step)
    assert stored is not None
    assert stored.status == ApprovalStatus.IN_FLIGHT


@pytest.mark.asyncio
async def test_runtimeerror_containing_require_does_not_release(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("operation may require retry after partial write")
    stored = approvals.find_step_approval(plan, step)
    assert stored is not None
    assert stored.status == ApprovalStatus.IN_FLIGHT


@pytest.mark.asyncio
async def test_transport_failure_before_send_can_auto_release(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(WriteTransportError):
        async with gate.write_session(intent):
            raise WriteTransportError(
                WriteFailureKind.CONNECTION_NOT_ESTABLISHED,
                "socket never connected",
            )
    stored = approvals.find_step_approval(plan, step)
    assert stored is not None
    assert stored.status == ApprovalStatus.APPROVED


@pytest.mark.asyncio
async def test_response_received_error_keeps_in_flight(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(WriteTransportError):
        async with gate.write_session(intent):
            raise WriteTransportError(
                WriteFailureKind.RESPONSE_RECEIVED,
                "BC returned 400 Contact already exists",
            )
    stored = approvals.find_step_approval(plan, step)
    assert stored is not None
    assert stored.status == ApprovalStatus.IN_FLIGHT


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------


def test_concurrent_decide_cannot_approve_twice(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _g, approvals = _gate(settings, repo)
    plan, _step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    d1 = approvals.build_test_decision(pending[0].id, approved=True)
    d2 = approvals.build_test_decision(pending[0].id, approved=True)
    results: list[str] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def _run(decision: ApprovalDecision) -> None:
        try:
            barrier.wait(timeout=5)
            approvals.decide(decision)
            results.append("ok")
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_run, d1)
        f2 = pool.submit(_run, d2)
        f1.result(timeout=10)
        f2.result(timeout=10)

    assert len(results) == 1
    assert len(errors) == 1
    stored = repo.get_approval(pending[0].id)
    assert stored is not None
    assert stored.status == ApprovalStatus.APPROVED


@pytest.mark.asyncio
async def test_concurrent_resolve_cannot_consume_twice(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("drop")
    req = approvals.find_step_approval(plan, step)
    assert req and req.status == ApprovalStatus.IN_FLIGHT
    approvals.set_outcome_oracle(
        StaticOutcomeOracle(
            OutcomeVerification(
                outcome=OperationOutcome.CONFIRMED_EXECUTED,
                evidence={"id": "1"},
                message="exists",
            )
        )
    )

    async def _resolve() -> str:
        try:
            out = await approvals.resolve_in_flight(req.id, plan=plan, step=step)
            return out.status.value
        except Exception as exc:  # noqa: BLE001
            return f"err:{type(exc).__name__}"

    import asyncio

    a, b = await asyncio.gather(_resolve(), _resolve())
    statuses = {a, b}
    assert ApprovalStatus.CONSUMED.value in statuses
    # Second attempt must fail or see already-consumed
    assert any(s.startswith("err:") or s == ApprovalStatus.CONSUMED.value for s in statuses)
    final = repo.get_approval(req.id)
    assert final is not None
    assert final.status == ApprovalStatus.CONSUMED


def test_posting_remains_disabled() -> None:
    assert Settings().test_allow_posting is False
