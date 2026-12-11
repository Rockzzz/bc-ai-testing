"""Human-in-the-loop approval models."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from bc_ai_testing.models.scenario import OperationKind


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    AUTO_APPROVED = "auto_approved"


class ApprovalRequest(BaseModel):
    """Request for a human to approve a mutating test operation."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    plan_id: str
    step_id: str
    operation: OperationKind
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    risk_level: str = Field(default="medium", description="low | medium | high | critical")
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    decided_at: datetime | None = None
    decided_by: str | None = None
    reason: str | None = None
    expires_at: datetime | None = None


class ApprovalDecision(BaseModel):
    """Decision payload submitted by a human or policy engine."""

    request_id: str
    approved: bool
    decided_by: str = "human"
    reason: str | None = None
