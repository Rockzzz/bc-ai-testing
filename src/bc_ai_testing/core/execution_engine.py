"""Execute approved test plan steps via registered adapters."""

from __future__ import annotations

from datetime import datetime, timezone

from bc_ai_testing.adapters.al_test.adapter import AlTestAdapter
from bc_ai_testing.adapters.base import AdapterContext, BaseAdapter
from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.verification_engine import VerificationEngine
from bc_ai_testing.models.execution import (
    ExecutionResult,
    StepResult,
    StepResultStatus,
    TestRunStatus,
)
from bc_ai_testing.models.plan import TestPlan
from bc_ai_testing.models.scenario import AdapterType


class ExecutionEngine:
    def __init__(
        self,
        approval_manager: ApprovalManager,
        verification: VerificationEngine | None = None,
        adapters: dict[AdapterType, BaseAdapter] | None = None,
    ) -> None:
        self._approvals = approval_manager
        self._verification = verification or VerificationEngine()
        self._adapters = adapters or {
            AdapterType.BC_API: BcApiAdapter(),
            AdapterType.AL_TEST: AlTestAdapter(),
            AdapterType.PLAYWRIGHT: PlaywrightAdapter(),
        }

    async def execute(self, plan: TestPlan) -> ExecutionResult:
        context = AdapterContext()
        step_results: list[StepResult] = []
        overall = TestRunStatus.PASSED

        for step in sorted(plan.steps, key=lambda s: s.order):
            try:
                self._approvals.ensure_step_approved(plan, step)
            except PermissionError as exc:
                result = StepResult(
                    step_id=step.id,
                    name=step.name,
                    status=StepResultStatus.BLOCKED,
                    error=str(exc),
                )
                step_results.append(result)
                return ExecutionResult(
                    plan_id=plan.id,
                    status=TestRunStatus.BLOCKED,
                    steps=step_results,
                    context=context.variables,
                    message=str(exc),
                )

            adapter = self._adapters.get(step.adapter)
            if adapter is None:
                result = StepResult(
                    step_id=step.id,
                    name=step.name,
                    status=StepResultStatus.ERROR,
                    error=f"No adapter registered for {step.adapter.value}",
                )
                step_results.append(result)
                overall = TestRunStatus.FAILED
                break

            started = datetime.now(timezone.utc)
            running = StepResult(
                step_id=step.id,
                name=step.name,
                status=StepResultStatus.RUNNING,
                started_at=started,
            )
            adapter_result = await adapter.execute(step, context)
            finished = datetime.now(timezone.utc)
            running.finished_at = finished
            running.duration_ms = int((finished - started).total_seconds() * 1000)
            running.output = adapter_result.output
            running.screenshots = adapter_result.screenshots

            if not adapter_result.success:
                running.status = StepResultStatus.FAILED
                running.error = adapter_result.error
                step_results.append(running)
                overall = TestRunStatus.FAILED
                break

            assertion_results = self._verification.evaluate_step(step, adapter_result.output)
            running.assertion_results = [r.model_dump(mode="json") for r in assertion_results]
            if any(r.outcome.value == "failed" or r.outcome.value == "error" for r in assertion_results):
                running.status = StepResultStatus.FAILED
                running.error = "One or more assertions failed"
                step_results.append(running)
                overall = TestRunStatus.FAILED
                break

            running.status = StepResultStatus.PASSED
            step_results.append(running)

        return ExecutionResult(
            plan_id=plan.id,
            status=overall,
            steps=step_results,
            context=context.variables,
        )
