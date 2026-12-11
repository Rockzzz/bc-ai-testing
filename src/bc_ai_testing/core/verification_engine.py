"""Assertion evaluation against step outputs and shared context."""

from __future__ import annotations

import re
from typing import Any

from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AssertionOperator, AssertionSpec
from bc_ai_testing.models.verification import (
    AssertionOutcome,
    AssertionResult,
    VerificationReport,
)


class VerificationEngine:
    def evaluate_step(
        self,
        step: TestPlanStep,
        output: dict[str, Any],
    ) -> list[AssertionResult]:
        results: list[AssertionResult] = []
        for assertion in step.assertions:
            results.append(self._evaluate(assertion, output))
        return results

    def build_report(
        self,
        plan_id: str,
        run_id: str,
        step_assertion_payloads: list[dict[str, Any]],
    ) -> VerificationReport:
        results = [AssertionResult.model_validate(item) for item in step_assertion_payloads]
        report = VerificationReport(plan_id=plan_id, run_id=run_id, results=results)
        for item in results:
            if item.outcome == AssertionOutcome.PASSED:
                report.passed += 1
            elif item.outcome == AssertionOutcome.FAILED:
                report.failed += 1
            elif item.outcome == AssertionOutcome.ERROR:
                report.errored += 1
            else:
                report.skipped += 1
        return report

    def _evaluate(self, assertion: AssertionSpec, data: dict[str, Any]) -> AssertionResult:
        try:
            actual = self._resolve_path(data, assertion.path)
            passed = self._compare(assertion.operator, actual, assertion.expected)
            return AssertionResult(
                name=assertion.name,
                path=assertion.path,
                operator=assertion.operator.value,
                expected=assertion.expected,
                actual=actual,
                outcome=AssertionOutcome.PASSED if passed else AssertionOutcome.FAILED,
                message=None if passed else f"Assertion '{assertion.name}' failed",
            )
        except Exception as exc:  # noqa: BLE001
            return AssertionResult(
                name=assertion.name,
                path=assertion.path,
                operator=assertion.operator.value,
                expected=assertion.expected,
                actual=None,
                outcome=AssertionOutcome.ERROR,
                message=str(exc),
            )

    @staticmethod
    def _resolve_path(data: Any, path: str) -> Any:
        current: Any = data
        for part in path.split("."):
            if part == "":
                continue
            if isinstance(current, dict):
                if part not in current:
                    # OData often wraps entities under "value"
                    if "value" in current and isinstance(current["value"], list) and part.isdigit():
                        current = current["value"][int(part)]
                        continue
                    raise KeyError(f"Path segment '{part}' not found")
                current = current[part]
            elif isinstance(current, list):
                current = current[int(part)]
            else:
                raise KeyError(f"Cannot traverse '{part}' on {type(current).__name__}")
        return current

    @staticmethod
    def _compare(operator: AssertionOperator, actual: Any, expected: Any) -> bool:
        if operator == AssertionOperator.EQUALS:
            return actual == expected
        if operator == AssertionOperator.NOT_EQUALS:
            return actual != expected
        if operator == AssertionOperator.CONTAINS:
            return expected in actual if actual is not None else False
        if operator == AssertionOperator.GREATER_THAN:
            return actual > expected
        if operator == AssertionOperator.LESS_THAN:
            return actual < expected
        if operator == AssertionOperator.EXISTS:
            return actual is not None
        if operator == AssertionOperator.NOT_EXISTS:
            return actual is None
        if operator == AssertionOperator.MATCHES:
            return bool(re.search(str(expected), str(actual)))
        raise ValueError(f"Unknown operator: {operator}")
