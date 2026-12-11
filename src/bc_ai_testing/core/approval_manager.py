"""Human-in-the-loop approval lifecycle."""

from __future__ import annotations

from datetime import datetime, timezone

from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.models.approval import ApprovalDecision, ApprovalRequest, ApprovalStatus
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.storage.repository import TestRepository


class ApprovalManager:
    """Creates and resolves approval requests for mutating steps."""

    def __init__(
        self,
        repository: TestRepository,
        policy: PolicyEngine | None = None,
    ) -> None:
        self._repo = repository
        self._policy = policy or PolicyEngine()

    def create_for_step(self, plan: TestPlan, step: TestPlanStep) -> ApprovalRequest | None:
        if not self._policy.requires_approval(step.operation, step.requires_approval):
            if self._policy.may_auto_approve(step.operation):
                step.approved = True
                request = ApprovalRequest(
                    plan_id=plan.id,
                    step_id=step.id,
                    operation=step.operation,
                    summary=f"Auto-approved: {step.name}",
                    details={"params": step.params},
                    risk_level=self._policy.risk_level(step.operation),
                    status=ApprovalStatus.AUTO_APPROVED,
                    decided_at=datetime.now(timezone.utc),
                    decided_by="policy",
                    reason=f"approval_mode allows {step.operation.value}",
                )
                self._repo.save_approval(request)
                return request
            step.approved = True
            return None

        request = ApprovalRequest(
            plan_id=plan.id,
            step_id=step.id,
            operation=step.operation,
            summary=f"Approve step '{step.name}' ({step.operation.value})",
            details={
                "description": step.description,
                "adapter": step.adapter.value,
                "params": step.params,
            },
            risk_level=self._policy.risk_level(step.operation),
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

    def decide(self, decision: ApprovalDecision) -> ApprovalRequest:
        request = self._repo.get_approval(decision.request_id)
        if request is None:
            raise KeyError(f"Unknown approval request: {decision.request_id}")
        if request.status not in {ApprovalStatus.PENDING}:
            raise ValueError(f"Approval {request.id} is already {request.status.value}")

        request.status = (
            ApprovalStatus.APPROVED if decision.approved else ApprovalStatus.REJECTED
        )
        request.decided_at = datetime.now(timezone.utc)
        request.decided_by = decision.decided_by
        request.reason = decision.reason
        self._repo.save_approval(request)

        plan = self._repo.get_plan(request.plan_id)
        if plan:
            for step in plan.steps:
                if step.id == request.step_id:
                    step.approved = decision.approved
                    break
            self._repo.save_plan(plan)
        return request

    def list_pending(self, plan_id: str | None = None) -> list[ApprovalRequest]:
        return self._repo.list_pending_approvals(plan_id)

    def ensure_step_approved(self, plan: TestPlan, step: TestPlanStep) -> None:
        if not self._policy.requires_approval(step.operation, step.requires_approval):
            return
        if not step.approved:
            raise PermissionError(
                f"Step '{step.id}' ({step.name}) requires human approval before execution"
            )
