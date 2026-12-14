"""Human-in-the-loop approval lifecycle with session-bound proof and outcome oracles."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.core.approval_session import (
    InteractiveSessionRegistry,
    compute_session_proof,
)
from bc_ai_testing.core.outcome_oracle import (
    OperationOutcome,
    OutcomeOracle,
    UnavailableOutcomeOracle,
)
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.models.approval import ApprovalDecision, ApprovalRequest, ApprovalStatus
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.secrets.credential_store import CredentialStore
from bc_ai_testing.storage.repository import TestRepository

FORBIDDEN_APPROVAL_CHANNELS = frozenset(
    {"mcp", "agent", "ai", "assistant", "llm", "cli", "shell", "cursor", "claude"}
)

# Process-local locks keyed by approval id (supplements SQLite IMMEDIATE locks)
_approval_locks: dict[str, threading.Lock] = {}
_approval_locks_guard = threading.Lock()


def _lock_for(request_id: str) -> threading.Lock:
    with _approval_locks_guard:
        if request_id not in _approval_locks:
            _approval_locks[request_id] = threading.Lock()
        return _approval_locks[request_id]


def operation_fingerprint(
    *,
    operation: str,
    adapter: str,
    params: dict[str, Any],
    tenant_id: str,
    environment_id: str,
    company_id: str,
) -> str:
    payload = {
        "operation": operation,
        "adapter": adapter,
        "params": params,
        "tenant_id": tenant_id,
        "environment_id": environment_id,
        "company_id": company_id,
    }
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ApprovalManager:
    """Creates and resolves approval requests for mutating steps."""

    def __init__(
        self,
        repository: TestRepository,
        policy: PolicyEngine | None = None,
        settings: Settings | None = None,
        credentials: CredentialStore | None = None,
        session_registry: InteractiveSessionRegistry | None = None,
        outcome_oracle: OutcomeOracle | None = None,
        *,
        enable_test_harness: bool = False,
    ) -> None:
        self._repo = repository
        self._settings = settings or get_settings()
        self._policy = policy or PolicyEngine(self._settings)
        self._credentials = credentials or CredentialStore(self._settings)
        self._sessions = session_registry or InteractiveSessionRegistry(
            self._settings.data_dir / "interactive_sessions.db"
        )
        self._oracle: OutcomeOracle = outcome_oracle or UnavailableOutcomeOracle()
        # Explicit constructor-only test double. Never set from env/CLI/MCP/Settings.
        self._enable_test_harness = bool(enable_test_harness)

    @property
    def sessions(self) -> InteractiveSessionRegistry:
        return self._sessions

    def set_outcome_oracle(self, oracle: OutcomeOracle) -> None:
        self._oracle = oracle

    def fingerprint_for_step(self, step: TestPlanStep) -> str:
        s = self._settings
        return operation_fingerprint(
            operation=step.operation.value,
            adapter=step.adapter.value,
            params=step.params,
            tenant_id=s.bc_tenant_id,
            environment_id=s.bc_environment_id,
            company_id=s.bc_company_id,
        )

    def create_for_step(self, plan: TestPlan, step: TestPlanStep) -> ApprovalRequest | None:
        if not self._policy.requires_approval(step.operation, step.requires_approval):
            if self._policy.may_auto_approve(step.operation):
                step.approved = True
                request = ApprovalRequest(
                    plan_id=plan.id,
                    step_id=step.id,
                    operation=step.operation,
                    adapter=step.adapter,
                    summary=f"Auto-approved: {step.name}",
                    details={
                        "params": step.params,
                        "operation_risk": self._policy.operation_risk(
                            step.operation, step.params
                        ).value,
                    },
                    risk_level=self._policy.risk_level(step.operation, step.params),
                    status=ApprovalStatus.AUTO_APPROVED,
                    decided_at=datetime.now(timezone.utc),
                    decided_by="policy",
                    reason=f"approval_mode allows readonly {step.operation.value}",
                    operation_fingerprint=self.fingerprint_for_step(step),
                    tenant_id=self._settings.bc_tenant_id,
                    environment_id=self._settings.bc_environment_id,
                    company_id=self._settings.bc_company_id,
                )
                self._repo.save_approval(request)
                return request
            step.approved = True
            return None

        now = datetime.now(timezone.utc)
        request = ApprovalRequest(
            plan_id=plan.id,
            step_id=step.id,
            operation=step.operation,
            adapter=step.adapter,
            summary=f"Approve step '{step.name}' ({step.operation.value})",
            details={
                "description": step.description,
                "adapter": step.adapter.value,
                "params": step.params,
                "operation_risk": self._policy.operation_risk(
                    step.operation, step.params
                ).value,
            },
            risk_level=self._policy.risk_level(step.operation, step.params),
            expires_at=now + timedelta(seconds=self._settings.approval_ttl_seconds),
            operation_fingerprint=self.fingerprint_for_step(step),
            tenant_id=self._settings.bc_tenant_id,
            environment_id=self._settings.bc_environment_id,
            company_id=self._settings.bc_company_id,
        )
        self._repo.save_approval(request)
        return request

    def prepare_plan_approvals(self, plan: TestPlan) -> list[ApprovalRequest]:
        requests: list[ApprovalRequest] = []
        for step in plan.steps:
            request = self.create_for_step(plan, step)
            if request and request.status == ApprovalStatus.PENDING:
                requests.append(request)
        self._repo.save_plan(plan)
        return requests

    def build_test_decision(
        self,
        request_id: str,
        *,
        approved: bool = True,
        reason: str | None = None,
    ) -> ApprovalDecision:
        """Register a real interactive session for unit tests (harness only)."""
        if not self._enable_test_harness:
            raise PermissionError(
                "Test decisions require ApprovalManager(enable_test_harness=True). "
                "This cannot be enabled via environment variables, CLI, or MCP."
            )
        request = self._repo.get_approval(request_id)
        if request is None:
            raise KeyError(f"Unknown approval request: {request_id}")
        gate_secret = self._credentials.require_secret(self._settings.approval_gate_secret_name)
        record = self._sessions.create_session(
            request,
            approved_intent=approved,
            ttl_seconds=min(900, self._settings.approval_ttl_seconds),
        )
        proof = compute_session_proof(
            gate_secret=gate_secret,
            session_id=record.session_id,
            request_id=record.request_id,
            nonce=record.nonce,
            operation_fingerprint=record.operation_fingerprint,
            tenant_id=record.tenant_id,
            environment_id=record.environment_id,
            company_id=record.company_id,
            approved=approved,
            expires_at=record.expires_at,
        )
        return ApprovalDecision(
            request_id=request_id,
            approved=approved,
            session_id=record.session_id,
            proof_token=proof,
            decided_by="pytest",
            reason=reason,
            source_channel="test",
        )

    def decide(self, decision: ApprovalDecision) -> ApprovalRequest:
        channel = (decision.source_channel or "").strip().lower()
        if channel in FORBIDDEN_APPROVAL_CHANNELS:
            raise PermissionError(
                f"Approval channel '{channel}' is not trusted — "
                "AI agents and non-interactive CLI spoofing cannot approve operations. "
                "Bare source_channel/decided_by are not identity proof."
            )

        trusted_channels = {c.lower() for c in self._settings.trusted_approval_channels}
        if self._enable_test_harness:
            trusted_channels.add("test")

        if channel not in trusted_channels:
            raise PermissionError(
                f"Approval channel '{channel}' is not trusted. "
                "Required: interactive-cli with a registered session proof. "
                "source_channel and decided_by are not accepted as proof of human identity."
            )

        if channel == "test" and not self._enable_test_harness:
            raise PermissionError(
                "Test approval channel is disabled outside the explicit test harness"
            )

        decided_by = (decision.decided_by or "").strip()
        if not decided_by:
            raise PermissionError("decided_by is required (audit label only)")

        with _lock_for(decision.request_id):
            request = self._repo.get_approval(decision.request_id)
            if request is None:
                raise KeyError(f"Unknown approval request: {decision.request_id}")
            if request.status != ApprovalStatus.PENDING:
                raise ValueError(f"Approval {request.id} is already {request.status.value}")
            if request.expires_at and datetime.now(timezone.utc) > request.expires_at:
                expired = request.model_copy(deep=True)
                expired.status = ApprovalStatus.EXPIRED
                expired.revision += 1
                self._repo.transition_approval(
                    request.id,
                    from_status=ApprovalStatus.PENDING.value,
                    updated=expired,
                    expected_revision=request.revision,
                )
                raise PermissionError(f"Approval {request.id} has expired")

            # Validate proof before CAS; consume after successful transition
            self._assert_session_proof(decision, request)

            updated = request.model_copy(deep=True)
            updated.status = (
                ApprovalStatus.APPROVED if decision.approved else ApprovalStatus.REJECTED
            )
            updated.decided_at = datetime.now(timezone.utc)
            updated.decided_by = decided_by
            updated.reason = decision.reason
            updated.revision = request.revision + 1
            committed = self._repo.transition_approval(
                request.id,
                from_status=ApprovalStatus.PENDING.value,
                updated=updated,
                expected_revision=request.revision,
            )
            if committed is None:
                raise ValueError(
                    f"Approval {request.id} could not be decided (concurrent modification)"
                )

            self._sessions.consume_atomically(
                decision.session_id,
                expected_request_id=request.id,
                expected_fingerprint=request.operation_fingerprint,
                expected_tenant=request.tenant_id,
                expected_environment=request.environment_id,
                expected_company=request.company_id,
                expected_approved=decision.approved,
            )

            plan = self._repo.get_plan(committed.plan_id)
            if plan:
                for step in plan.steps:
                    if step.id == committed.step_id:
                        step.approved = decision.approved
                        break
                self._repo.save_plan(plan)
            return committed

    def _assert_session_proof(
        self,
        decision: ApprovalDecision,
        request: ApprovalRequest,
    ) -> None:
        """Validate registered session + bound HMAC (does not consume)."""
        if not decision.session_id or not decision.proof_token:
            raise PermissionError(
                "Approval requires a registered interactive session proof. "
                "source_channel and decided_by are not accepted as identity proof."
            )

        try:
            gate_secret = self._credentials.require_secret(
                self._settings.approval_gate_secret_name
            )
        except LookupError as exc:
            raise PermissionError(
                f"Approval gate secret '{self._settings.approval_gate_secret_name}' "
                "is not configured"
            ) from exc

        session = self._sessions.get(decision.session_id)
        if session is None:
            raise PermissionError(
                "No registered interactive approval session for this proof"
            )
        if session.is_consumed:
            raise PermissionError("Interactive approval session already consumed")
        if session.is_expired:
            raise PermissionError("Interactive approval session has expired")
        if session.request_id != request.id:
            raise PermissionError("Interactive session request_id mismatch")
        if session.operation_fingerprint != request.operation_fingerprint:
            raise PermissionError("Interactive session fingerprint mismatch")
        if (
            session.tenant_id != request.tenant_id
            or session.environment_id != request.environment_id
            or session.company_id != request.company_id
        ):
            raise PermissionError("Interactive session target identity mismatch")
        if session.approved_intent != decision.approved:
            raise PermissionError("Interactive session approved-intent mismatch")

        expected = compute_session_proof(
            gate_secret=gate_secret,
            session_id=session.session_id,
            request_id=session.request_id,
            nonce=session.nonce,
            operation_fingerprint=session.operation_fingerprint,
            tenant_id=session.tenant_id,
            environment_id=session.environment_id,
            company_id=session.company_id,
            approved=decision.approved,
            expires_at=session.expires_at,
        )
        if not hmac.compare_digest(decision.proof_token, expected):
            raise PermissionError(
                "Invalid interactive approval proof — "
                "proof must be bound to a registered session nonce and operation"
            )

    def _consume_session_proof(
        self,
        decision: ApprovalDecision,
        request: ApprovalRequest,
    ) -> None:
        """Validate and consume session atomically (used by IN_FLIGHT release)."""
        self._assert_session_proof(decision, request)
        self._sessions.consume_atomically(
            decision.session_id,
            expected_request_id=request.id,
            expected_fingerprint=request.operation_fingerprint,
            expected_tenant=request.tenant_id,
            expected_environment=request.environment_id,
            expected_company=request.company_id,
            expected_approved=decision.approved,
        )

    def list_pending(self, plan_id: str | None = None) -> list[ApprovalRequest]:
        return self._repo.list_pending_approvals(plan_id)

    def find_step_approval(self, plan: TestPlan, step: TestPlanStep) -> ApprovalRequest | None:
        matches = [
            a
            for a in self._repo.list_approvals_for_plan(plan.id)
            if a.step_id == step.id
        ]
        if not matches:
            return None
        matches.sort(key=lambda a: a.created_at, reverse=True)
        return matches[0]

    def ensure_step_approved(self, plan: TestPlan, step: TestPlanStep) -> None:
        if not self._policy.requires_approval(step.operation, step.requires_approval):
            return
        if not step.approved:
            raise PermissionError(
                f"Step '{step.id}' ({step.name}) requires human approval before execution"
            )

    def ensure_write_approved(self, plan: TestPlan, step: TestPlanStep) -> ApprovalRequest:
        if not self._policy.step_is_mutating(step.operation, step.params):
            raise PermissionError("ensure_write_approved called for non-mutating step")

        request = self.find_step_approval(plan, step)
        if request is None:
            raise PermissionError(
                f"No approval request found for mutating step '{step.id}'"
            )

        if request.status == ApprovalStatus.CONSUMED or request.consumed_at is not None:
            raise PermissionError(
                f"Approval {request.id} was already consumed and cannot be replayed"
            )
        if request.status == ApprovalStatus.IN_FLIGHT:
            raise PermissionError(
                f"Approval {request.id} is in-flight after an interrupted write. "
                "Outcome is uncertain — a human must resolve it "
                "(bc-ai-testing approvals resolve …) before any retry."
            )
        if request.status == ApprovalStatus.EXPIRED:
            raise PermissionError(f"Approval {request.id} has expired")
        if request.expires_at and datetime.now(timezone.utc) > request.expires_at:
            request.status = ApprovalStatus.EXPIRED
            self._repo.save_approval(request)
            raise PermissionError(f"Approval {request.id} has expired")
        if request.status != ApprovalStatus.APPROVED:
            raise PermissionError(
                f"Step '{step.id}' lacks a valid human approval "
                f"(status={request.status.value})"
            )

        expected = self.fingerprint_for_step(step)
        if not request.operation_fingerprint or request.operation_fingerprint != expected:
            raise PermissionError(
                f"Approval {request.id} fingerprint mismatch — "
                "parameters, operation, adapter, or target identity changed after approval"
            )

        s = self._settings
        if (
            request.tenant_id != s.bc_tenant_id
            or request.environment_id != s.bc_environment_id
            or request.company_id != s.bc_company_id
        ):
            raise PermissionError(
                f"Approval {request.id} is bound to a different tenant/environment/company"
            )

        if not step.approved:
            raise PermissionError(
                f"Step '{step.id}' ({step.name}) requires human approval before execution"
            )
        return request

    def begin_write(self, plan: TestPlan, step: TestPlanStep) -> ApprovalRequest:
        """Atomically mark approval in-flight (CAS) immediately before the side effect."""
        request = self.ensure_write_approved(plan, step)
        with _lock_for(request.id):
            fresh = self._repo.get_approval(request.id)
            if fresh is None:
                raise PermissionError("Approval disappeared")
            if fresh.status != ApprovalStatus.APPROVED:
                raise PermissionError(
                    f"Cannot begin write: approval is {fresh.status.value}"
                )
            updated = fresh.model_copy(deep=True)
            updated.status = ApprovalStatus.IN_FLIGHT
            updated.in_flight_at = datetime.now(timezone.utc)
            updated.idempotency_key = updated.idempotency_key or str(uuid4())
            updated.revision = fresh.revision + 1
            committed = self._repo.transition_approval(
                fresh.id,
                from_status=ApprovalStatus.APPROVED.value,
                updated=updated,
                expected_revision=fresh.revision,
            )
            if committed is None:
                raise PermissionError(
                    f"Cannot begin write: approval {fresh.id} lost a concurrency race "
                    "(another process may have started this operation)"
                )
            return committed

    def complete_write(self, plan: TestPlan, step: TestPlanStep) -> None:
        """Consume approval after a confirmed successful write (CAS)."""
        request = self.find_step_approval(plan, step)
        if request is None:
            raise PermissionError("No approval to complete")
        with _lock_for(request.id):
            fresh = self._repo.get_approval(request.id)
            if fresh is None:
                raise PermissionError("Approval disappeared")
            if fresh.status == ApprovalStatus.CONSUMED:
                raise PermissionError(f"Approval {fresh.id} already consumed")
            if fresh.status not in {ApprovalStatus.IN_FLIGHT, ApprovalStatus.APPROVED}:
                raise PermissionError(
                    f"Cannot complete write from status {fresh.status.value}"
                )
            from_status = fresh.status
            updated = fresh.model_copy(deep=True)
            updated.status = ApprovalStatus.CONSUMED
            updated.consumed_at = datetime.now(timezone.utc)
            updated.revision = fresh.revision + 1
            committed = self._repo.transition_approval(
                fresh.id,
                from_status=from_status.value,
                updated=updated,
                expected_revision=fresh.revision,
            )
            if committed is None:
                raise PermissionError(
                    f"Cannot complete write: approval {fresh.id} concurrency conflict"
                )
            step.approved = False
            self._repo.save_plan(plan)

    def release_write_after_clear_failure(self, plan: TestPlan, step: TestPlanStep) -> None:
        """Return approval to APPROVED when transport proves the request was never sent."""
        request = self.find_step_approval(plan, step)
        if request is None:
            return
        with _lock_for(request.id):
            fresh = self._repo.get_approval(request.id)
            if fresh is None or fresh.status != ApprovalStatus.IN_FLIGHT:
                return
            updated = fresh.model_copy(deep=True)
            updated.status = ApprovalStatus.APPROVED
            updated.in_flight_at = None
            updated.revision = fresh.revision + 1
            committed = self._repo.transition_approval(
                fresh.id,
                from_status=ApprovalStatus.IN_FLIGHT.value,
                updated=updated,
                expected_revision=fresh.revision,
            )
            if committed is None:
                return
            step.approved = True
            self._repo.save_plan(plan)

    def leave_in_flight_uncertain(self, plan: TestPlan, step: TestPlanStep) -> None:
        """Keep IN_FLIGHT after interrupt/unknown outcome — blocks automatic retry."""
        request = self.find_step_approval(plan, step)
        if request is None:
            return
        with _lock_for(request.id):
            fresh = self._repo.get_approval(request.id)
            if fresh is None:
                return
            if fresh.status != ApprovalStatus.IN_FLIGHT:
                updated = fresh.model_copy(deep=True)
                updated.status = ApprovalStatus.IN_FLIGHT
                updated.in_flight_at = datetime.now(timezone.utc)
                updated.idempotency_key = updated.idempotency_key or secrets.token_hex(16)
                updated.revision = fresh.revision + 1
                self._repo.transition_approval(
                    fresh.id,
                    from_status=fresh.status.value,
                    updated=updated,
                    expected_revision=fresh.revision,
                )
            step.approved = False
            self._repo.save_plan(plan)

    async def resolve_in_flight(
        self,
        request_id: str,
        *,
        plan: TestPlan | None = None,
        step: TestPlanStep | None = None,
        mark_consumed: bool | None = None,
        human_release_session_id: str | None = None,
        human_release_proof: str | None = None,
        decided_by: str | None = None,
        reason: str | None = None,
        oracle: OutcomeOracle | None = None,
    ) -> ApprovalRequest:
        """Resolve IN_FLIGHT using an independent outcome oracle (P0.2 C2).

        Human assertion alone cannot mark consumed or release. An oracle must
        confirm EXECUTED (→ CONSUMED) or ABSENT (→ APPROVED only with a fresh
        interactive session proof). UNKNOWN keeps IN_FLIGHT.
        """
        with _lock_for(request_id):
            request = self._repo.get_approval(request_id)
            if request is None:
                raise KeyError(f"Unknown approval request: {request_id}")
            if request.status != ApprovalStatus.IN_FLIGHT:
                raise ValueError(
                    f"Approval {request_id} is not in-flight ({request.status.value})"
                )

            resolved_plan = plan or self._repo.get_plan(request.plan_id)
            if resolved_plan is None:
                raise LookupError(f"Plan not found for approval {request_id}")
            resolved_step = step
            if resolved_step is None:
                for candidate in resolved_plan.steps:
                    if candidate.id == request.step_id:
                        resolved_step = candidate
                        break
            if resolved_step is None:
                raise LookupError(f"Step not found for approval {request_id}")

            active_oracle = oracle or self._oracle
            verification = await active_oracle.verify(request, resolved_plan, resolved_step)

            if verification.outcome != OperationOutcome.UNKNOWN and not verification.binds_to(
                request
            ):
                raise PermissionError(
                    "Outcome oracle evidence is not bound to this operation fingerprint "
                    "and target identity — keeping IN_FLIGHT"
                )

            if verification.outcome == OperationOutcome.CONFIRMED_EXECUTED:
                if mark_consumed is False:
                    raise PermissionError(
                        "Oracle confirmed the write EXECUTED — cannot release to APPROVED"
                    )
                updated = request.model_copy(deep=True)
                updated.status = ApprovalStatus.CONSUMED
                updated.consumed_at = datetime.now(timezone.utc)
                updated.reason = reason or verification.message or request.reason
                if decided_by:
                    updated.decided_by = decided_by
                updated.revision = request.revision + 1
                committed = self._repo.transition_approval(
                    request_id,
                    from_status=ApprovalStatus.IN_FLIGHT.value,
                    updated=updated,
                    expected_revision=request.revision,
                )
                if committed is None:
                    raise ValueError(
                        f"Approval {request_id} could not be consumed (concurrent resolution)"
                    )
                for s in resolved_plan.steps:
                    if s.id == committed.step_id:
                        s.approved = False
                        break
                self._repo.save_plan(resolved_plan)
                return committed

            if verification.outcome == OperationOutcome.UNKNOWN:
                if mark_consumed is not None:
                    raise PermissionError(
                        "Cannot release or consume IN_FLIGHT without a confirming "
                        f"outcome oracle. Oracle reported UNKNOWN: {verification.message}"
                    )
                return request

            # CONFIRMED_ABSENT
            if mark_consumed is True:
                raise PermissionError(
                    "Cannot mark CONSUMED when oracle confirmed the write is ABSENT"
                )
            if not human_release_session_id or not human_release_proof:
                raise PermissionError(
                    "CONFIRMED_ABSENT requires a registered interactive release "
                    "session proof. Human assertion alone is not accepted as evidence "
                    "that a write did not occur — the outcome oracle already confirmed "
                    "absence; the session proof authorizes the controlled release."
                )
            release_decision = ApprovalDecision(
                request_id=request_id,
                approved=True,
                session_id=human_release_session_id,
                proof_token=human_release_proof,
                decided_by=decided_by or "interactive-human",
                reason=reason,
                source_channel="interactive-cli",
            )
            self._assert_session_proof(release_decision, request)

            updated = request.model_copy(deep=True)
            updated.status = ApprovalStatus.APPROVED
            updated.in_flight_at = None
            updated.reason = reason or verification.message or request.reason
            if decided_by:
                updated.decided_by = decided_by
            updated.revision = request.revision + 1
            committed = self._repo.transition_approval(
                request_id,
                from_status=ApprovalStatus.IN_FLIGHT.value,
                updated=updated,
                expected_revision=request.revision,
            )
            if committed is None:
                raise ValueError(
                    f"Approval {request_id} could not be released (concurrent resolution)"
                )
            self._sessions.consume_atomically(
                release_decision.session_id,
                expected_request_id=request.id,
                expected_fingerprint=request.operation_fingerprint,
                expected_tenant=request.tenant_id,
                expected_environment=request.environment_id,
                expected_company=request.company_id,
                expected_approved=True,
            )
            for s in resolved_plan.steps:
                if s.id == committed.step_id:
                    s.approved = True
                    break
            self._repo.save_plan(resolved_plan)
            return committed

    def consume_for_step(self, plan: TestPlan, step: TestPlanStep) -> None:
        self.begin_write(plan, step)
        self.complete_write(plan, step)
