"""Scenario definition models loaded from YAML/JSON."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class FunctionalArea(StrEnum):
    SALES = "sales"
    PURCHASE = "purchase"
    FINANCE = "finance"
    INVENTORY = "inventory"
    WAREHOUSE = "warehouse"
    MANUFACTURING = "manufacturing"
    HR = "hr"
    SERVICE = "service"
    PROJECTS = "projects"
    CUSTOM = "custom"
    CROSS_MODULE = "cross_module"


class AdapterType(StrEnum):
    BC_API = "bc_api"
    AL_TEST = "al_test"
    AL_RUNNER = "al_runner"
    TEST_TOOLKIT = "test_toolkit"
    PLAYWRIGHT = "playwright"
    # Read-only desktop observation through Freefall MCP (adapters/freefall).
    # Off unless ENABLE_COMPUTER_USE=true.
    COMPUTER_USE = "computer_use"
    COMPOSITE = "composite"


class EvidenceLevel(StrEnum):
    """What must be true before a step is a pass."""

    BUSINESS_OUTCOME = "business_outcome"
    AL_TEST = "al_test"
    UI_WORKFLOW = "ui_workflow"
    COPILOT_OR_AGENT = "copilot_or_agent"
    PERFORMANCE = "performance"


class OperationKind(StrEnum):
    READ = "read"
    QUERY = "query"
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    POST = "post"
    RELEASE = "release"
    SHIP = "ship"
    INVOICE = "invoice"
    RECEIVE = "receive"
    DISCOVER = "discover"
    VERIFY = "verify"
    REPORT = "report"
    UI_ACTION = "ui_action"
    CUSTOM = "custom"


class AssertionOperator(StrEnum):
    EQUALS = "equals"
    NOT_EQUALS = "not_equals"
    CONTAINS = "contains"
    GREATER_THAN = "greater_than"
    LESS_THAN = "less_than"
    EXISTS = "exists"
    NOT_EXISTS = "not_exists"
    MATCHES = "matches"


class AssertionSpec(BaseModel):
    """Expected outcome check against execution context or BC data."""

    name: str
    path: str = Field(description="Dot-path into context or API response, e.g. order.status")
    operator: AssertionOperator = AssertionOperator.EQUALS
    expected: Any = None
    description: str | None = None


class ScenarioStep(BaseModel):
    """Single executable step inside a scenario."""

    id: str
    name: str
    adapter: AdapterType
    operation: OperationKind
    description: str | None = None
    evidence_level: EvidenceLevel = EvidenceLevel.BUSINESS_OUTCOME
    engine_id: str | None = None
    requires_approval: bool | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    assertions: list[AssertionSpec] = Field(default_factory=list)
    on_failure: str = Field(default="abort", description="abort | continue | skip_remaining")
    timeout_seconds: int | None = None

    @field_validator("id")
    @classmethod
    def _non_empty_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("step id must be non-empty")
        return value


class ScenarioDefinition(BaseModel):
    """Full scenario definition from YAML/JSON."""

    id: str
    name: str
    description: str
    area: FunctionalArea
    tags: list[str] = Field(default_factory=list)
    version: str = "1.0"
    adapters: list[AdapterType] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    steps: list[ScenarioStep]
    cleanup_steps: list[ScenarioStep] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("steps")
    @classmethod
    def _at_least_one_step(cls, value: list[ScenarioStep]) -> list[ScenarioStep]:
        if not value:
            raise ValueError("scenario must have at least one step")
        return value


class ScenarioSummary(BaseModel):
    """Lightweight scenario descriptor for discovery/listing."""

    id: str
    name: str
    description: str
    area: FunctionalArea
    tags: list[str] = Field(default_factory=list)
    step_count: int
    adapters: list[AdapterType] = Field(default_factory=list)
    mutating: bool = False
