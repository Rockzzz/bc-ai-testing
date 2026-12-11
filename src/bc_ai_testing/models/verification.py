"""Verification / assertion result models."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class AssertionOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    SKIPPED = "skipped"


class AssertionResult(BaseModel):
    name: str
    path: str
    operator: str
    expected: Any = None
    actual: Any = None
    outcome: AssertionOutcome
    message: str | None = None


class VerificationReport(BaseModel):
    plan_id: str
    run_id: str
    passed: int = 0
    failed: int = 0
    errored: int = 0
    skipped: int = 0
    results: list[AssertionResult] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def success(self) -> bool:
        return self.failed == 0 and self.errored == 0
