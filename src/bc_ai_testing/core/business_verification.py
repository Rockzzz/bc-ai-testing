"""Independent read-only evidence for a business outcome.

A passing assertion on the write response, or on a later unrelated read,
does not verify the write. Verification is a separate read whose identity
matches the identity the plan asked for.
"""

from __future__ import annotations

from typing import Any

from bc_ai_testing.models.execution import StepResult, StepResultStatus
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import EvidenceLevel, OperationKind

_READ_OPERATIONS = frozenset(
    {OperationKind.READ, OperationKind.QUERY, OperationKind.VERIFY}
)


def apply_independent_read(
    plan_steps: list[TestPlanStep],
    results: list[StepResult],
    read_step: TestPlanStep,
    read_output: dict[str, Any] | None,
) -> None:
    """Mark an unverified write complete only from a distinct identity-matched read."""
    if read_step.operation not in _READ_OPERATIONS:
        return
    if not isinstance(read_output, dict):
        return
    if read_output.get("verification_source") != "independent_read":
        return
    identity = read_output.get("identity")
    if not isinstance(identity, dict) or not identity:
        return
    steps_by_id = {step.id: step for step in plan_steps}
    for result in results:
        if result.status != StepResultStatus.UNKNOWN:
            continue
        step = steps_by_id.get(result.step_id)
        if step is None or step.evidence_level != EvidenceLevel.BUSINESS_OUTCOME:
            continue
        if step.operation in _READ_OPERATIONS:
            continue
        expected = step.params.get("expect_identity")
        if not isinstance(expected, dict) or not expected:
            continue
        if read_output is result.output:
            continue
        if any(identity.get(key) != value for key, value in expected.items()):
            continue
        result.business_verification = "complete"
        result.status = StepResultStatus.PASSED
        result.error = None
