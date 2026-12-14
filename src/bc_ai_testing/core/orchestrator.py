"""High-level test orchestration: discover → plan → approve → execute → report."""

from __future__ import annotations

from datetime import datetime, timezone

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.environment_guard import EnvironmentGuard
from bc_ai_testing.core.environment_type import (
    AdminCenterEnvironmentTypeVerifier,
    EnvironmentTypeVerifier,
)
from bc_ai_testing.core.execution_engine import ExecutionEngine
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate
from bc_ai_testing.core.verification_engine import VerificationEngine
from bc_ai_testing.models.approval import ApprovalDecision, ApprovalRequest
from bc_ai_testing.models.execution import TestRun, TestRunStatus
from bc_ai_testing.models.plan import PlanStatus, TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import ScenarioDefinition, ScenarioSummary
from bc_ai_testing.reporting.generator import ReportGenerator
from bc_ai_testing.scenarios.registry import ScenarioRegistry
from bc_ai_testing.storage.database import Database
from bc_ai_testing.storage.repository import TestRepository


class TestOrchestrator:
    """Primary façade used by the MCP server and CLI."""

    __test__ = False  # Prevent pytest from collecting this as a test class


    def __init__(
        self,
        settings: Settings | None = None,
        registry: ScenarioRegistry | None = None,
        repository: TestRepository | None = None,
        type_verifier: EnvironmentTypeVerifier | None = None,
        *,
        enable_test_harness: bool = False,
    ) -> None:
        self.settings = settings or get_settings()
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)

        self.registry = registry or ScenarioRegistry(self.settings.scenarios_dir)
        if not self.registry._scenarios:  # noqa: SLF001 - bootstrap cache
            self.registry.reload()

        database = Database(self.settings.database_path)
        self.repository = repository or TestRepository(database)
        self.policy = PolicyEngine(self.settings)
        if type_verifier is not None:
            self.type_verifier: EnvironmentTypeVerifier | None = type_verifier
        elif self.settings.require_live_environment_type:
            self.type_verifier = AdminCenterEnvironmentTypeVerifier(self.settings)
        else:
            self.type_verifier = None
        self.environment_guard = EnvironmentGuard(
            self.settings, type_verifier=self.type_verifier
        )
        # enable_test_harness is constructor-only (pytest). CLI/MCP never pass True.
        self.approvals = ApprovalManager(
            self.repository,
            self.policy,
            self.settings,
            enable_test_harness=enable_test_harness,
        )
        self.safety_gate = SafetyGate(
            settings=self.settings,
            policy=self.policy,
            environment_guard=self.environment_guard,
            approvals=self.approvals,
            type_verifier=self.type_verifier,
        )
        self.verification = VerificationEngine()
        self.execution = ExecutionEngine(
            self.approvals,
            self.verification,
            safety_gate=self.safety_gate,
            settings=self.settings,
        )
        self.reports = ReportGenerator(self.settings.reports_dir)

    # --- Discovery ---------------------------------------------------------

    def list_scenarios(
        self,
        area: str | None = None,
        tag: str | None = None,
        query: str | None = None,
    ) -> list[ScenarioSummary]:
        return self.registry.list(area=area, tag=tag, query=query)

    def get_scenario(self, scenario_id: str) -> ScenarioDefinition:
        return self.registry.require(scenario_id)

    def discover_from_request(self, request: str, limit: int = 10) -> list[ScenarioSummary]:
        return self.registry.search_natural_language(request, limit=limit)

    def reload_scenarios(self) -> int:
        return self.registry.reload()

    # --- Planning ----------------------------------------------------------

    def create_plan_from_request(
        self,
        request: str,
        *,
        scenario_ids: list[str] | None = None,
        title: str | None = None,
    ) -> TestPlan:
        selected_ids = scenario_ids or [s.id for s in self.discover_from_request(request, limit=5)]
        if not selected_ids:
            raise ValueError(
                "No matching scenarios found. Provide scenario_ids or add scenarios "
                "under the scenarios/ directory."
            )

        steps: list[TestPlanStep] = []
        areas: list[str] = []
        order = 0
        for scenario_id in selected_ids:
            scenario = self.registry.require(scenario_id)
            areas.append(scenario.area.value)
            for scenario_step in scenario.steps:
                requires = self.policy.requires_approval(
                    scenario_step.operation,
                    scenario_step.requires_approval,
                )
                steps.append(
                    TestPlanStep(
                        id=f"{scenario.id}::{scenario_step.id}",
                        name=scenario_step.name,
                        scenario_id=scenario.id,
                        scenario_step_id=scenario_step.id,
                        adapter=scenario_step.adapter,
                        operation=scenario_step.operation,
                        description=scenario_step.description,
                        evidence_level=scenario_step.evidence_level,
                        engine_id=scenario_step.engine_id,
                        requires_approval=requires,
                        params=scenario_step.params,
                        assertions=scenario_step.assertions,
                        order=order,
                    )
                )
                order += 1

        plan = TestPlan(
            title=title or f"Test plan for: {request[:80]}",
            objective=request,
            natural_language_request=request,
            status=PlanStatus.DRAFT,
            area_hints=sorted(set(areas)),
            scenario_ids=selected_ids,
            steps=steps,
        )
        self.repository.save_plan(plan)
        return plan

    def submit_plan_for_approval(self, plan_id: str) -> dict:
        plan = self._require_plan(plan_id)
        pending = self.approvals.prepare_plan_approvals(plan)
        plan = self._require_plan(plan_id)
        if pending:
            plan.status = PlanStatus.AWAITING_APPROVAL
        else:
            plan.status = PlanStatus.APPROVED
            for step in plan.steps:
                step.approved = True
        self.repository.save_plan(plan)
        return {
            "plan_id": plan.id,
            "status": plan.status.value,
            "pending_approvals": [r.model_dump(mode="json") for r in pending],
            "auto_approved_steps": [
                s.id for s in plan.steps if s.approved and not s.requires_approval
            ],
        }

    def decide_approval(self, decision: ApprovalDecision) -> ApprovalRequest:
        """Record a human approval decision from a trusted channel only."""
        request = self.approvals.decide(decision)
        plan = self._require_plan(request.plan_id)
        if not self.approvals.list_pending(plan.id):
            if any(
                not s.approved
                for s in plan.steps
                if self.policy.requires_approval(s.operation, s.requires_approval)
            ):
                plan.status = PlanStatus.REJECTED
            else:
                plan.status = PlanStatus.APPROVED
            self.repository.save_plan(plan)
        return request

    def list_pending_approvals(self, plan_id: str | None = None) -> list[ApprovalRequest]:
        return self.approvals.list_pending(plan_id)

    def get_plan(self, plan_id: str) -> TestPlan:
        return self._require_plan(plan_id)

    # --- Execution ---------------------------------------------------------

    async def execute_plan(self, plan_id: str) -> TestRun:
        plan = self._require_plan(plan_id)
        if plan.status not in {PlanStatus.APPROVED, PlanStatus.AWAITING_APPROVAL}:
            # Allow awaiting only if all required approvals already granted
            if plan.pending_approvals and plan.status != PlanStatus.APPROVED:
                raise PermissionError(
                    f"Plan {plan_id} is not fully approved (status={plan.status.value})"
                )
        if plan.pending_approvals:
            raise PermissionError(
                f"Plan {plan_id} still has {len(plan.pending_approvals)} pending approval(s)"
            )

        plan.status = PlanStatus.EXECUTING
        self.repository.save_plan(plan)

        run = TestRun(
            plan_id=plan.id,
            title=plan.title,
            status=TestRunStatus.RUNNING,
            natural_language_request=plan.natural_language_request,
            started_at=datetime.now(timezone.utc),
        )
        self.repository.save_run(run)

        result = await self.execution.execute(plan)
        run.step_results = result.steps
        run.status = result.status
        run.finished_at = datetime.now(timezone.utc)

        assertion_payloads: list[dict] = []
        for step in result.steps:
            assertion_payloads.extend(step.assertion_results)
        verification = self.verification.build_report(plan.id, run.id, assertion_payloads)
        run.verification_summary = verification.model_dump(mode="json")

        report_paths = self.reports.generate(plan, run, verification)
        run.report_paths = report_paths
        for path in report_paths:
            fmt = "markdown" if path.endswith(".md") else "json"
            self.repository.save_report_path(run.id, fmt, path)

        if (
            result.status == TestRunStatus.PASSED
            and result.steps
            and all(step.status.value == "passed" for step in result.steps)
            and all(step.status.value != "unknown" for step in result.steps)
        ):
            plan.status = PlanStatus.COMPLETED
        elif result.status == TestRunStatus.BLOCKED:
            plan.status = PlanStatus.AWAITING_APPROVAL
        else:
            # NOT_RUN, UNKNOWN, and FAILED are unfinished. A planned step is not COMPLETED.
            plan.status = PlanStatus.FAILED

        self.repository.save_run(run)
        self.repository.save_plan(plan)
        return run

    def get_run(self, run_id: str) -> TestRun:
        run = self.repository.get_run(run_id)
        if run is None:
            raise KeyError(f"Unknown run: {run_id}")
        return run

    def list_runs(self, limit: int = 20) -> list[TestRun]:
        return self.repository.list_runs(limit=limit)

    def _require_plan(self, plan_id: str) -> TestPlan:
        plan = self.repository.get_plan(plan_id)
        if plan is None:
            raise KeyError(f"Unknown plan: {plan_id}")
        return plan
