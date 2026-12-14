"""Independent operation-outcome verification for IN_FLIGHT recovery (P0.2/P0.4).

Human assertion alone is never evidence that a write did or did not occur.
Oracle evidence must bind to the exact approval operation and target identity.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from bc_ai_testing.models.approval import ApprovalRequest
from bc_ai_testing.models.plan import TestPlan, TestPlanStep


class OperationOutcome(StrEnum):
    CONFIRMED_EXECUTED = "confirmed_executed"
    CONFIRMED_ABSENT = "confirmed_absent"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class OutcomeVerification:
    outcome: OperationOutcome
    evidence: dict[str, Any] = field(default_factory=dict)
    message: str = ""

    def binds_to(self, request: ApprovalRequest) -> bool:
        """Evidence must cite the same fingerprint and target as the approval."""
        fp = str(self.evidence.get("operation_fingerprint") or "")
        tenant = str(self.evidence.get("tenant_id") or "")
        env = str(self.evidence.get("environment_id") or "")
        company = str(self.evidence.get("company_id") or "")
        if not fp or fp != request.operation_fingerprint:
            return False
        if tenant and tenant != request.tenant_id:
            return False
        if env and env != request.environment_id:
            return False
        if company and company != request.company_id:
            return False
        return True


class OutcomeOracle(ABC):
    """Probe whether the intended Business Central side effect occurred."""

    @abstractmethod
    async def verify(
        self,
        request: ApprovalRequest,
        plan: TestPlan,
        step: TestPlanStep,
    ) -> OutcomeVerification:
        """Return an evidence-backed outcome. Prefer UNKNOWN over guessing."""


class StaticOutcomeOracle(OutcomeOracle):
    """Test double — returns a fixed outcome; auto-binds evidence to the request."""

    def __init__(self, verification: OutcomeVerification, *, bind_to_request: bool = True) -> None:
        self._verification = verification
        self._bind = bind_to_request

    async def verify(
        self,
        request: ApprovalRequest,
        plan: TestPlan,
        step: TestPlanStep,
    ) -> OutcomeVerification:
        if not self._bind:
            if self._verification.outcome != OperationOutcome.UNKNOWN and not self._verification.binds_to(
                request
            ):
                return OutcomeVerification(
                    outcome=OperationOutcome.UNKNOWN,
                    evidence={"oracle": "unbound_evidence"},
                    message="Oracle evidence is not bound to this operation/target",
                )
            return self._verification
        evidence = dict(self._verification.evidence)
        evidence.setdefault("operation_fingerprint", request.operation_fingerprint)
        evidence.setdefault("tenant_id", request.tenant_id)
        evidence.setdefault("environment_id", request.environment_id)
        evidence.setdefault("company_id", request.company_id)
        return OutcomeVerification(
            outcome=self._verification.outcome,
            evidence=evidence,
            message=self._verification.message,
        )


class UnavailableOutcomeOracle(OutcomeOracle):
    """Default production oracle when no reliable probe is configured."""

    async def verify(
        self,
        request: ApprovalRequest,
        plan: TestPlan,
        step: TestPlanStep,
    ) -> OutcomeVerification:
        return OutcomeVerification(
            outcome=OperationOutcome.UNKNOWN,
            evidence={
                "oracle": "unavailable",
                "operation_fingerprint": request.operation_fingerprint,
                "tenant_id": request.tenant_id,
                "environment_id": request.environment_id,
                "company_id": request.company_id,
            },
            message=(
                "No reliable Business Central outcome oracle is configured. "
                "IN_FLIGHT cannot be released."
            ),
        )
