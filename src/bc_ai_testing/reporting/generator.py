"""Generate Markdown and JSON test reports."""

from __future__ import annotations

import json
from pathlib import Path

from bc_ai_testing.models.execution import TestRun
from bc_ai_testing.models.plan import TestPlan
from bc_ai_testing.models.verification import VerificationReport


class ReportGenerator:
    def __init__(self, output_dir: Path) -> None:
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate(
        self,
        plan: TestPlan,
        run: TestRun,
        verification: VerificationReport,
    ) -> list[str]:
        paths: list[str] = []
        md_path = self.output_dir / f"run_{run.id}.md"
        json_path = self.output_dir / f"run_{run.id}.json"

        md_path.write_text(self._markdown(plan, run, verification), encoding="utf-8")
        json_path.write_text(
            json.dumps(
                {
                    "plan": plan.model_dump(mode="json"),
                    "run": run.model_dump(mode="json"),
                    "verification": verification.model_dump(mode="json"),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        paths.extend([str(md_path), str(json_path)])
        return paths

    def _markdown(
        self,
        plan: TestPlan,
        run: TestRun,
        verification: VerificationReport,
    ) -> str:
        lines = [
            f"# Test Report: {plan.title}",
            "",
            f"- **Run ID:** `{run.id}`",
            f"- **Plan ID:** `{plan.id}`",
            f"- **Status:** `{run.status.value}`",
            f"- **Request:** {plan.natural_language_request}",
            f"- **Started:** {run.started_at}",
            f"- **Finished:** {run.finished_at}",
            "",
            "## Verification Summary",
            "",
            f"- Passed: {verification.passed}",
            f"- Failed: {verification.failed}",
            f"- Errored: {verification.errored}",
            f"- Skipped: {verification.skipped}",
            "",
            "## Steps",
            "",
        ]
        for step in run.step_results:
            lines.append(f"### {step.name} (`{step.step_id}`)")
            lines.append(f"- Status: `{step.status.value}`")
            if step.duration_ms is not None:
                lines.append(f"- Duration: {step.duration_ms} ms")
            if step.error:
                lines.append(f"- Error: {step.error}")
            if step.assertion_results:
                lines.append("- Assertions:")
                for assertion in step.assertion_results:
                    outcome = assertion.get("outcome", "?")
                    name = assertion.get("name", "?")
                    lines.append(f"  - `{outcome}` {name}")
            lines.append("")
        return "\n".join(lines)
