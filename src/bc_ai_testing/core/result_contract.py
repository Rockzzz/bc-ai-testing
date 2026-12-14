"""Map an executed step onto engine status and business verification.

Engine success is not a business-outcome pass. HTTP 200, a click, a toast,
and a process exit code stay evidence on the engine side.
"""

from __future__ import annotations

from bc_ai_testing.models.execution import StepResultStatus
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import EvidenceLevel


def classify_executed_step(
    step: TestPlanStep, *, mutating: bool
) -> tuple[StepResultStatus, str, str]:
    """Return status, engine_status, and business_verification.

    Call this only after the engine ran and its own checks passed.
    Business verification stays absent until an independent read says otherwise.
    """
    evidence = step.evidence_level
    if evidence == EvidenceLevel.PERFORMANCE:
        return StepResultStatus.UNKNOWN, "recorded", "absent"
    if evidence == EvidenceLevel.COPILOT_OR_AGENT:
        return StepResultStatus.UNKNOWN, "passed", "absent"
    if evidence == EvidenceLevel.BUSINESS_OUTCOME and mutating:
        return StepResultStatus.UNKNOWN, "passed", "absent"
    if evidence == EvidenceLevel.UI_WORKFLOW and mutating:
        return StepResultStatus.UNKNOWN, "passed", "absent"
    return StepResultStatus.PASSED, "passed", "absent"
