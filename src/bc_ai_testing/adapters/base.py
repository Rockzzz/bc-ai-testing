"""Base adapter contract with mandatory safety-gate integration."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType


class ExecutionDisposition(StrEnum):
    """Whether the adapter actually ran the step.

    ``NOT_RUN`` is not a pass. A planned or skipped execution must use this
    value with ``success=False`` so the orchestrator cannot complete the run.
    """

    EXECUTED = "executed"
    NOT_RUN = "not_run"

if TYPE_CHECKING:
    from bc_ai_testing.core.safety_gate import SafetyGate, WriteIntent


@dataclass
class AdapterContext:
    """Shared mutable context passed across steps in a run."""

    variables: dict[str, Any] = field(default_factory=dict)
    last_output: dict[str, Any] = field(default_factory=dict)
    plan: TestPlan | None = None


@dataclass
class AdapterResult:
    success: bool
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    screenshots: list[str] = field(default_factory=list)
    disposition: ExecutionDisposition = ExecutionDisposition.EXECUTED
    phase_timings_ms: dict[str, int] = field(default_factory=dict)


def _resolve_placeholders(value: Any, variables: dict[str, Any]) -> Any:
    if isinstance(value, str) and value.startswith("{{") and value.endswith("}}") and value.count("{{") == 1:
        name = value[2:-2].strip()
        return variables.get(name, value)
    if isinstance(value, dict):
        return {key: _resolve_placeholders(item, variables) for key, item in value.items()}
    if isinstance(value, list):
        return [_resolve_placeholders(item, variables) for item in value]
    return value


class BaseAdapter(ABC):
    adapter_type: AdapterType

    def __init__(self, safety_gate: SafetyGate | None = None) -> None:
        self._safety_gate = safety_gate

    def bind_safety_gate(self, safety_gate: SafetyGate) -> None:
        self._safety_gate = safety_gate

    @abstractmethod
    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        """Execute a single plan step (must use write_session for mutating work)."""

    def resolve_params(self, step: TestPlanStep, context: AdapterContext) -> dict[str, Any]:
        """Replace whole-string ``{{var}}`` placeholders, including nested values."""
        return _resolve_placeholders(step.params, context.variables)

    def _require_gate(self) -> SafetyGate:
        if self._safety_gate is None:
            raise PermissionError(
                f"Adapter {self.adapter_type.value} has no safety gate bound — writes blocked"
            )
        return self._safety_gate

    def _build_intent(
        self,
        step: TestPlanStep,
        context: AdapterContext,
        params: dict[str, Any],
        **kwargs: Any,
    ) -> WriteIntent:
        from bc_ai_testing.core.safety_gate import WriteIntent

        return WriteIntent(
            adapter=self.adapter_type,
            operation=step.operation,
            params=params,
            plan=context.plan,
            step=step,
            **kwargs,
        )

    @asynccontextmanager
    async def _write_session(self, intent: WriteIntent) -> AsyncIterator[None]:
        gate = self._require_gate()
        async with gate.write_session(intent):
            yield
