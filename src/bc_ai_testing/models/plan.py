"""Structured test plans generated from natural language or scenarios."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, ClassVar
from uuid import uuid4

from pydantic import BaseModel, Field

from bc_ai_testing.models.scenario import (
    AdapterType,
    AssertionSpec,
    EvidenceLevel,
    OperationKind,
)


class PlanStatus(StrEnum):
    DRAFT = "draft"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TestPlanStep(BaseModel):
    """Executable step inside a generated test plan."""

    __test__: ClassVar[bool] = False

    id: str
    name: str
    scenario_id: str | None = None
    scenario_step_id: str | None = None
    adapter: AdapterType
    operation: OperationKind
    description: str | None = None
    evidence_level: EvidenceLevel = EvidenceLevel.BUSINESS_OUTCOME
    engine_id: str | None = None
    requires_approval: bool = True
    approved: bool = False
    params: dict[str, Any] = Field(default_factory=dict)
    assertions: list[AssertionSpec] = Field(default_factory=list)
    order: int = 0


class TestPlan(BaseModel):
    """Human-approvable structured plan produced for an AI testing request."""

    __test__: ClassVar[bool] = False

    id: str = Field(default_factory=lambda: str(uuid4()))
    title: str
    objective: str
    natural_language_request: str
    status: PlanStatus = PlanStatus.DRAFT
    area_hints: list[str] = Field(default_factory=list)
    scenario_ids: list[str] = Field(default_factory=list)
    steps: list[TestPlanStep] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def mutating_steps(self) -> list[TestPlanStep]:
        readonly = {
            OperationKind.READ,
            OperationKind.QUERY,
            OperationKind.DISCOVER,
            OperationKind.VERIFY,
            OperationKind.REPORT,
        }
        return [s for s in self.steps if s.operation not in readonly]

    @property
    def pending_approvals(self) -> list[TestPlanStep]:
        return [s for s in self.steps if s.requires_approval and not s.approved]
