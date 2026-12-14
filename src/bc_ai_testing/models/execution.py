"""Test run and step execution models."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, ClassVar
from uuid import uuid4

from pydantic import BaseModel, Field


class TestRunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    NOT_RUN = "not_run"
    UNKNOWN = "unknown"
    CANCELLED = "cancelled"
    PARTIAL = "partial"


class StepResultStatus(StrEnum):
    PENDING = "pending"
    SKIPPED = "skipped"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    BLOCKED = "blocked"
    NOT_RUN = "not_run"
    UNKNOWN = "unknown"
    ERROR = "error"


class StepResult(BaseModel):
    """Outcome of a single plan/scenario step."""

    step_id: str
    name: str
    status: StepResultStatus = StepResultStatus.PENDING
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    phase_timings_ms: dict[str, int] = Field(default_factory=dict)
    engine_status: str | None = None
    business_verification: str = "absent"
    ambiguous: bool = False
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    assertion_results: list[dict[str, Any]] = Field(default_factory=list)
    screenshots: list[str] = Field(default_factory=list)
    approval_id: str | None = None


class ExecutionResult(BaseModel):
    """Aggregated execution outcome for a plan."""

    plan_id: str
    status: TestRunStatus
    steps: list[StepResult] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    message: str | None = None


class TestRun(BaseModel):
    """Persisted test run record."""

    __test__: ClassVar[bool] = False

    id: str = Field(default_factory=lambda: str(uuid4()))
    plan_id: str
    title: str
    status: TestRunStatus = TestRunStatus.PENDING
    natural_language_request: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    step_results: list[StepResult] = Field(default_factory=list)
    verification_summary: dict[str, Any] = Field(default_factory=dict)
    report_paths: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = Field(default_factory=dict)
