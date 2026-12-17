"""Execute approved test plan steps via registered adapters."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from bc_ai_testing.adapters.al_runner.adapter import AlRunnerAdapter
from bc_ai_testing.adapters.al_test.adapter import AlTestAdapter
from bc_ai_testing.adapters.base import AdapterContext, BaseAdapter, ExecutionDisposition
from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
from bc_ai_testing.adapters.bc_api.client import BusinessCentralClient
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.blocked_scenarios import BLOCKED_SCENARIO_IDS, BLOCKED_SCENARIO_REASON
from bc_ai_testing.core.business_verification import apply_independent_read
from bc_ai_testing.core.engine_selector import EngineSelectionError, resolve_step_engine
from bc_ai_testing.core.environment_guard import EnvironmentGuard
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.result_contract import classify_executed_step
from bc_ai_testing.core.safety_gate import SafetyGate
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
        safety_gate: SafetyGate | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._approvals = approval_manager
        self._verification = verification or VerificationEngine()
        self._settings = settings or get_settings()
        self._safety_gate = safety_gate
        if self._safety_gate is not None:
            self._safety_gate.bind_approvals(approval_manager)

        env_guard = EnvironmentGuard(self._settings)
        client = BusinessCentralClient(
            settings=self._settings,
            environment_guard=env_guard,
        )
        self._adapters = adapters or {
            AdapterType.BC_API: BcApiAdapter(client=client, safety_gate=self._safety_gate),
            AdapterType.AL_TEST: AlTestAdapter(
                settings=self._settings, safety_gate=self._safety_gate
            ),
            AdapterType.PLAYWRIGHT: PlaywrightAdapter(
                settings=self._settings, safety_gate=self._safety_gate
            ),
        }
        if self._safety_gate is not None:
            for adapter in self._adapters.values():
                adapter.bind_safety_gate(self._safety_gate)
        self._engines: dict[str, BaseAdapter] = {
            adapter_type.value: adapter for adapter_type, adapter in self._adapters.items()
        }
        self._policy = PolicyEngine(self._settings)
        if self._settings.enable_al_runner and AdapterType.AL_RUNNER.value not in self._engines:
            runner = AlRunnerAdapter(settings=self._settings, safety_gate=self._safety_gate)
            self._engines[AdapterType.AL_RUNNER.value] = runner
        if (
            self._settings.enable_computer_use
            and AdapterType.COMPUTER_USE.value not in self._engines
        ):
            from bc_ai_testing.adapters.freefall.adapter import FreefallAdapter

            self._engines[AdapterType.COMPUTER_USE.value] = FreefallAdapter(
                settings=self._settings, safety_gate=self._safety_gate
            )

    async def execute(self, plan: TestPlan) -> ExecutionResult:
        context = AdapterContext(plan=plan)
        step_results: list[StepResult] = []
        overall = TestRunStatus.PASSED
        message: str | None = None

        for step in sorted(plan.steps, key=lambda s: s.order):
            if step.scenario_id in BLOCKED_SCENARIO_IDS:
                result = StepResult(
                    step_id=step.id,
                    name=step.name,
                    status=StepResultStatus.NOT_RUN,
                    error=BLOCKED_SCENARIO_REASON,
                    engine_status="not_run",
                    business_verification="absent",
                )
                step_results.append(result)
                overall = TestRunStatus.NOT_RUN
                message = BLOCKED_SCENARIO_REASON
                break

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

            try:
                chosen = resolve_step_engine(step, self._settings)
            except EngineSelectionError as exc:
                result = StepResult(
                    step_id=step.id,
                    name=step.name,
                    status=StepResultStatus.ERROR,
                    error=str(exc),
                    engine_status="not_run",
                    business_verification="absent",
                )
                step_results.append(result)
                overall = TestRunStatus.FAILED
                message = str(exc)
                break

            adapter = self._engines.get(chosen)
            if adapter is None:
                result = StepResult(
                    step_id=step.id,
                    name=step.name,
                    status=StepResultStatus.ERROR,
                    error=(
                        f"Engine '{chosen}' is not available. "
                        "Another engine will not be started."
                    ),
                    engine_status="not_run",
                    business_verification="absent",
                )
                step_results.append(result)
                overall = TestRunStatus.FAILED
                message = result.error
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
            running.phase_timings_ms = dict(adapter_result.phase_timings_ms)
            running.ambiguous = bool(adapter_result.output.get("ambiguous"))

            if running.ambiguous:
                running.status = StepResultStatus.UNKNOWN
                running.engine_status = "unknown"
                running.business_verification = "absent"
                running.error = adapter_result.error or "AL bridge outcome is ambiguous"
                step_results.append(running)
                overall = TestRunStatus.UNKNOWN
                message = running.error
                break

            if adapter_result.output.get("blocked") is True and not adapter_result.success:
                # The adapter refused to run safely (wrong mode, unverified screen,
                # unexpected dialog, disabled engine). Not a failure and not a pass.
                running.status = StepResultStatus.BLOCKED
                running.engine_status = "blocked"
                running.business_verification = "absent"
                running.error = adapter_result.error or "Step blocked by the adapter"
                step_results.append(running)
                overall = TestRunStatus.BLOCKED
                message = running.error
                break

            planned = adapter_result.output.get("mode") == "planned"
            if adapter_result.disposition == ExecutionDisposition.NOT_RUN or planned:
                running.status = StepResultStatus.NOT_RUN
                running.engine_status = "not_run"
                running.business_verification = "absent"
                running.error = (
                    adapter_result.error
                    or "Planned execution is not a completed test"
                )
                step_results.append(running)
                overall = _stronger_status(overall, TestRunStatus.NOT_RUN)
                message = running.error
                break

            if not adapter_result.success:
                running.status = StepResultStatus.FAILED
                running.engine_status = "failed"
                running.business_verification = "absent"
                running.error = adapter_result.error
                step_results.append(running)
                overall = TestRunStatus.FAILED
                break

            verify_started = time.perf_counter()
            assertion_results = self._verification.evaluate_step(step, adapter_result.output)
            running.phase_timings_ms["verification_ms"] = max(
                0, int((time.perf_counter() - verify_started) * 1000)
            )
            running.assertion_results = [r.model_dump(mode="json") for r in assertion_results]
            if any(r.outcome.value == "failed" or r.outcome.value == "error" for r in assertion_results):
                running.status = StepResultStatus.FAILED
                running.engine_status = "failed"
                running.business_verification = "absent"
                running.error = "One or more assertions failed"
                step_results.append(running)
                overall = TestRunStatus.FAILED
                break

            mutating = self._policy.step_is_mutating(step.operation, step.params)
            status, engine_status, business = classify_executed_step(step, mutating=mutating)
            running.status = status
            running.engine_status = engine_status
            running.business_verification = business
            if status == StepResultStatus.UNKNOWN:
                running.error = (
                    "The engine finished. The business outcome was not independently verified."
                )
            step_results.append(running)
            if running.status == StepResultStatus.PASSED and not mutating:
                apply_independent_read(plan.steps, step_results, step, adapter_result.output)
            if status == StepResultStatus.UNKNOWN:
                overall = _stronger_status(overall, TestRunStatus.UNKNOWN)
                message = running.error

        return ExecutionResult(
            plan_id=plan.id,
            status=_status_from_steps(step_results),
            steps=step_results,
            context=context.variables,
            message=message,
        )


_STATUS_RANK = {
    TestRunStatus.PASSED: 0,
    TestRunStatus.UNKNOWN: 1,
    TestRunStatus.NOT_RUN: 2,
    TestRunStatus.FAILED: 3,
    TestRunStatus.BLOCKED: 4,
}


def _stronger_status(current: TestRunStatus, new: TestRunStatus) -> TestRunStatus:
    """Keep the more serious unfinished status. PASSED never replaces a problem."""
    if _STATUS_RANK.get(new, 0) >= _STATUS_RANK.get(current, 0):
        return new
    return current


def _status_from_steps(steps: list[StepResult]) -> TestRunStatus:
    """Derive the run status from step rows. A later pass cannot erase UNKNOWN."""
    if not steps:
        return TestRunStatus.NOT_RUN
    statuses = [step.status for step in steps]
    if any(status == StepResultStatus.BLOCKED for status in statuses):
        return TestRunStatus.BLOCKED
    if any(status in {StepResultStatus.FAILED, StepResultStatus.ERROR} for status in statuses):
        return TestRunStatus.FAILED
    if any(status == StepResultStatus.NOT_RUN for status in statuses):
        return TestRunStatus.NOT_RUN
    if any(status == StepResultStatus.UNKNOWN for status in statuses):
        return TestRunStatus.UNKNOWN
    if all(status == StepResultStatus.PASSED for status in statuses):
        return TestRunStatus.PASSED
    return TestRunStatus.UNKNOWN
