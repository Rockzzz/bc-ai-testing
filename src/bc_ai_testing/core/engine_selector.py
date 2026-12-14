"""Choose one engine for a step. A refusal does not start a different engine."""

from __future__ import annotations

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.models.plan import TestPlanStep

_OPTIONAL_FLAGS = {
    "al_runner": "enable_al_runner",
    "test_toolkit": "enable_test_toolkit",
    "al_mcp": "enable_al_mcp",
    "evaluation": "enable_evaluation",
    "performance": "enable_performance_toolkit",
    "computer_use": "enable_computer_use",
}


class EngineSelectionError(ValueError):
    """The step does not name exactly one enabled engine."""


def resolve_step_engine(step: TestPlanStep, settings: Settings) -> str:
    """Return the single engine id for this step.

    ``engine_id`` and a one-item ``params.engines`` list must agree.
    A missing optional engine is an error. The caller must not substitute
    another adapter.
    """
    listed = step.params.get("engines") if isinstance(step.params, dict) else None
    if listed is not None:
        if not isinstance(listed, list) or len(listed) != 1 or not isinstance(listed[0], str):
            raise EngineSelectionError(
                "A step must name exactly one engine. Multiple engines are not run."
            )
        named = listed[0]
        if step.engine_id and step.engine_id != named:
            raise EngineSelectionError(
                "engine_id and params.engines name different engines"
            )
        chosen = named
    else:
        chosen = step.engine_id or step.adapter.value

    flag = _OPTIONAL_FLAGS.get(chosen)
    if flag is not None and not getattr(settings, flag):
        raise EngineSelectionError(
            f"Engine '{chosen}' is disabled. Another engine will not be started."
        )
    return chosen
