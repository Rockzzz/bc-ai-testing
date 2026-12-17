"""Generate Markdown and JSON test reports."""

from __future__ import annotations

import json
from pathlib import Path

from bc_ai_testing.core.hybrid_verdict import hybrid_verdict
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
                    "hybrid_verdict": hybrid_verdict(plan.steps, run.step_results),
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
        complete = sum(1 for step in run.step_results if step.business_verification == "complete")
        partial = sum(1 for step in run.step_results if step.business_verification == "partial")
        absent = sum(1 for step in run.step_results if step.business_verification == "absent")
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
            f"- Business verification complete: {complete}",
            f"- Business verification partial: {partial}",
            f"- Business verification absent: {absent}",
            "",
        ]
        hybrid = hybrid_verdict(plan.steps, run.step_results)
        if hybrid["layers"]:
            lines.extend(["## Verification Layers", ""])
            lines.append(f"- Verdict: {', '.join(f'`{label}`' for label in hybrid['labels'])}")
            for layer, verdict in hybrid["layers"].items():
                lines.append(f"- {layer.upper()}: `{verdict}`")
            lines.append("- A UI pass is evidence only; it is not a business pass.")
            lines.append("")
        lines.extend(["## Steps", ""])
        for step in run.step_results:
            lines.append(f"### {step.name} (`{step.step_id}`)")
            lines.append(f"- Status: `{step.status.value}`")
            if step.engine_status:
                lines.append(f"- Engine: `{step.engine_status}`")
            lines.append(f"- Business verification: `{step.business_verification}`")
            if step.duration_ms is not None:
                lines.append(f"- Duration: {step.duration_ms} ms")
            if step.phase_timings_ms:
                rendered = ", ".join(
                    f"{name}={value} ms" for name, value in step.phase_timings_ms.items()
                )
                lines.append(f"- Phase timings: {rendered}")
            if step.error:
                lines.append(f"- Error: {step.error}")
            if step.screenshots:
                lines.append("- Screenshots:")
                for path in step.screenshots:
                    lines.append(f"  - `{path}`")
            if step.assertion_results:
                lines.append("- Assertions:")
                for assertion in step.assertion_results:
                    outcome = assertion.get("outcome", "?")
                    name = assertion.get("name", "?")
                    actual = assertion.get("actual")
                    detail = f"  - `{outcome}` {name}"
                    if actual is not None:
                        detail += f" (actual: `{actual}`)"
                    lines.append(detail)
            lines.append("")
        return "\n".join(lines)
