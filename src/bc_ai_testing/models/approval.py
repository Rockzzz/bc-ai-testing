"""Human-in-the-loop approval models."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from bc_ai_testing.models.scenario import AdapterType, OperationKind


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    AUTO_APPROVED = "auto_approved"
    IN_FLIGHT = "in_flight"
    CONSUMED = "consumed"


class ApprovalRequest(BaseModel):
    """Request for a human to approve a mutating test operation."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    plan_id: str
    step_id: str
    operation: OperationKind
    adapter: AdapterType | None = None
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    risk_level: str = Field(default="medium", description="low | medium | high | critical")
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    decided_at: datetime | None = None
    decided_by: str | None = None
    reason: str | None = None
    expires_at: datetime | None = None
    consumed_at: datetime | None = None
    in_flight_at: datetime | None = None
    idempotency_key: str | None = None
    # Binding — exact operation identity
    operation_fingerprint: str = ""
    tenant_id: str = ""
    environment_id: str = ""
    company_id: str = ""
    # Optimistic concurrency for begin/complete/resolve
    revision: int = 0


class ApprovalDecision(BaseModel):
    """Decision payload backed by a registered interactive session."""

    request_id: str
    approved: bool
    session_id: str = ""
    proof_token: str = ""
    decided_by: str = Field(
        default="interactive-human",
        description="Audit label only — never treated as proof of identity",
    )
    reason: str | None = None
    source_channel: str = Field(
        default="interactive-cli",
        description="Audit label only — never treated as proof of identity",
    )
