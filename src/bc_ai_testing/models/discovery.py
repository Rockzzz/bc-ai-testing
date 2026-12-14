"""Structured read-only sandbox discovery report (P1)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class DiscoveryStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    BLOCKED = "blocked"


class CompanyDiscoveryItem(BaseModel):
    id: str
    name: str = ""
    display_name: str = ""
    allowlisted: bool = False


class SandboxDiscoveryReport(BaseModel):
    """Safe-to-print discovery report — never contains secrets or tokens."""

    id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: DiscoveryStatus = DiscoveryStatus.FAILED
    read_only: bool = True
    test_allow_posting: bool = False
    test_allow_irreversible: bool = False
    test_allow_destructive: bool = False

    authentication: dict[str, Any] = Field(default_factory=dict)
    environment: dict[str, Any] = Field(default_factory=dict)
    companies: list[CompanyDiscoveryItem] = Field(default_factory=list)
    allowlist_validation: dict[str, Any] = Field(default_factory=dict)
    endpoint_validation: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    def to_safe_dict(self) -> dict[str, Any]:
        """Serialize for CLI/MCP — credentials already redacted by construction."""
        return self.model_dump(mode="json")
