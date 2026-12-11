"""Base adapter contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType


@dataclass
class AdapterContext:
    """Shared mutable context passed across steps in a run."""

    variables: dict[str, Any] = field(default_factory=dict)
    last_output: dict[str, Any] = field(default_factory=dict)


@dataclass
class AdapterResult:
    success: bool
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    screenshots: list[str] = field(default_factory=list)


class BaseAdapter(ABC):
    adapter_type: AdapterType

    @abstractmethod
    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        """Execute a single plan step."""

    def resolve_params(self, step: TestPlanStep, context: AdapterContext) -> dict[str, Any]:
        """Replace ``{{var}}`` placeholders from context variables."""
        resolved: dict[str, Any] = {}
        for key, value in step.params.items():
            if isinstance(value, str) and value.startswith("{{") and value.endswith("}}"):
                var_name = value[2:-2].strip()
                resolved[key] = context.variables.get(var_name, value)
            else:
                resolved[key] = value
        return resolved
