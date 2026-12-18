"""Execution report for one scenario run: Markdown for people, JSON for tools.

A report states a Business Central result for one scenario. It is never a unit-test
count. Written to ``data/reports/scenario-runs/`` (git-ignored).
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bc_ai_testing.config.settings import Settings

PASS, FAIL, NOT_RUN, INCOMPLETE = "PASS", "FAIL", "NOT RUN", "INCOMPLETE"


@dataclass
class StepRecord:
    id: str
    name: str
    status: str  # PASS / FAIL / NOT RUN
    seconds: float = 0.0
    reason: str = ""
    error: str = ""
    actions: list[dict[str, Any]] = field(default_factory=list)
    phase_timings_ms: dict[str, int] = field(default_factory=dict)
    screenshots: list[str] = field(default_factory=list)


def overall_status(steps: list[StepRecord]) -> str:
    ran = [s for s in steps if s.status != NOT_RUN]
    if not ran:
        return NOT_RUN
    if any(s.status == FAIL for s in ran):
        return FAIL
    return PASS if len(ran) == len(steps) else INCOMPLETE


def checklist_coverage(scenario: Any, steps: list[StepRecord]) -> list[dict[str, Any]]:
    """Map each UAT checklist line (metadata.uat_checklist) to what checked it.

    Entry: {item, step} when a step's assertions check it, or {item, not_checked: why}.
    A line counts as covered only when its step ran and passed or failed (a FAIL is
    still a check). A step that did not run leaves the line unchecked.
    """
    meta = getattr(scenario, "metadata", {}) or {}
    by_id = {s.id: s for s in steps}
    out = []
    for entry in meta.get("uat_checklist") or []:
        if isinstance(entry, str):
            entry = {"item": entry}
        item = str(entry.get("item", ""))
        step = entry.get("step")
        if step and step in by_id and by_id[step].status in (PASS, FAIL):
            out.append({"item": item, "checked_by": step, "result": by_id[step].status})
        else:
            why = entry.get("not_checked") or (
                f"step {step} did not run" if step else "no assertion covers this line"
            )
            out.append({"item": item, "checked_by": None, "result": NOT_RUN, "why": why})
    return out


def final_status(scenario: Any, steps: list[StepRecord]) -> str:
    """Step status, then capped: PASS needs every UAT checklist line checked.

    A scenario that names UAT IDs but has no uat_checklist cannot PASS either: the
    assertions that ran may be the easy ones, not the business requirement.
    """
    status = overall_status(steps)
    if status != PASS:
        return status
    meta = getattr(scenario, "metadata", {}) or {}
    if meta.get("uat_ids") and not meta.get("uat_checklist"):
        return INCOMPLETE
    if any(c["checked_by"] is None for c in checklist_coverage(scenario, steps)):
        return INCOMPLETE
    return PASS


def records_under_test(scenario: Any) -> list[str]:
    """PO / document numbers from metadata.po or from bc_open filters."""
    meta = getattr(scenario, "metadata", {}) or {}
    if meta.get("po"):
        po = meta["po"]
        return [str(p) for p in po] if isinstance(po, list) else [str(po)]
    seen: list[str] = []
    for step in scenario.steps:
        for action in (step.params or {}).get("actions") or []:
            if isinstance(action, dict) and action.get("type") == "bc_open":
                for key in ("No.", "Document No."):
                    value = (action.get("filter") or {}).get(key)
                    if value and str(value) not in seen:
                        seen.append(str(value))
    return seen


def _cell(value: Any, limit: int | None = 160) -> str:
    text = json.dumps(value, default=str) if isinstance(value, (dict, list)) else str(value)
    text = text.replace("|", "\\|").replace("\n", " ")
    if limit is not None and len(text) > limit:
        return text[:limit]
    return text


def run_label(scenario: Any) -> str:
    """UAT ids when the scenario has them, otherwise the scenario id."""
    meta = getattr(scenario, "metadata", {}) or {}
    uat = meta.get("uat_ids") or []
    if isinstance(uat, str):
        uat = [uat]
    raw = "-".join(str(item) for item in uat) if uat else str(scenario.id)
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", raw).strip("-")
    return safe or "scenario"


def allocate_run_id(out_dir: Path, label: str, started: datetime) -> str:
    """``DB-B06-20261217-001``. The sequence is the next free number that day."""
    day = started.astimezone(UTC).strftime("%Y%m%d")
    prefix = f"{label}-{day}-"
    taken: list[int] = []
    if out_dir.exists():
        for path in out_dir.iterdir():
            name = path.stem if path.is_file() else path.name
            if not name.startswith(prefix):
                continue
            seq = name[len(prefix):].split("-", 1)[0]
            if seq.isdigit():
                taken.append(int(seq))
    return f"{prefix}{max(taken, default=0) + 1:03d}"


def _bundle_screenshots(steps: list[StepRecord], evidence_dir: Path) -> None:
    """Copy each screenshot into this run's folder. A missing file stays marked missing."""
    evidence_dir.mkdir(parents=True, exist_ok=True)
    kept_by_source: dict[str, str] = {}

    def keep(src: str, step_id: str) -> str:
        if src in kept_by_source:
            return kept_by_source[src]
        path = Path(src)
        if not path.is_file():
            kept_by_source[src] = f"missing:{path}"
            return kept_by_source[src]
        dest = evidence_dir / f"{step_id}-{path.name}"
        n = 2
        while dest.exists():
            dest = evidence_dir / f"{step_id}-{n}-{path.name}"
            n += 1
        shutil.copy2(path, dest)
        kept_by_source[src] = str(dest.resolve())
        return kept_by_source[src]

    for step in steps:
        step.screenshots = [keep(src, step.id) for src in step.screenshots]
        for action in step.actions:
            shot = action.get("screenshot")
            if isinstance(shot, str) and shot:
                action["screenshot"] = keep(shot, step.id)


def api_verification(scenario: Any, steps: list[StepRecord]) -> dict[str, Any]:
    """Expected-versus-actual from API steps that ran. Existence of a step is not a result."""
    scenario_steps = getattr(scenario, "steps", []) or []
    api_ids = {
        s.id
        for s in scenario_steps
        if getattr(getattr(s, "adapter", None), "value", getattr(s, "adapter", None)) == "bc_api"
    }
    if not api_ids:
        return {"status": "not in this scenario", "checks": []}
    checks: list[dict[str, Any]] = []
    ran = False
    for step in steps:
        if step.id not in api_ids or step.status == NOT_RUN:
            continue
        ran = True
        for action in step.actions:
            if action.get("type") != "bc_api":
                continue
            for check in action.get("checks") or []:
                checks.append({"step": step.id, **check})
    if not ran:
        return {"status": "not run", "checks": []}
    if not checks:
        return {"status": "not recorded", "checks": []}
    failed = sum(1 for check in checks if not check.get("ok"))
    return {
        "status": "recorded",
        "passed": len(checks) - failed,
        "failed": failed,
        "checks": checks,
    }


def _action_detail(action: dict[str, Any]) -> str:
    if action.get("error"):
        return "**" + _cell(action["error"]) + "**"
    for key in ("title", "dialog", "row", "fields", "after", "screenshot", "expanded"):
        if action.get(key) not in (None, "", []):
            return f"{key}: {_cell(action[key])}"
    if action.get("rows") is not None:
        return f"{len(action['rows'])} rows"
    return ""


def write_run_report(
    scenario: Any,
    settings: Settings,
    steps: list[StepRecord],
    started: datetime,
    seconds: float,
    out_dir: Path | None = None,
) -> tuple[Path, Path]:
    out_dir = out_dir or settings.data_dir / "reports" / "scenario-runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = getattr(scenario, "metadata", {}) or {}
    status = final_status(scenario, steps)
    coverage = checklist_coverage(scenario, steps)
    label = run_label(scenario)
    run_id = allocate_run_id(out_dir, label, started)
    _bundle_screenshots(steps, out_dir / run_id)
    uat_ids = meta.get("uat_ids", [])
    if isinstance(uat_ids, str):
        uat_ids = [uat_ids]
    shown_scenario = ", ".join(str(item) for item in uat_ids) if uat_ids else scenario.id
    api = api_verification(scenario, steps)
    api_line = api["status"]
    if api["status"] == "recorded":
        api_line = f"recorded ({api['passed']} passed, {api['failed']} failed)"

    summary = {
        "run_id": run_id,
        "scenario_id": scenario.id,
        "name": scenario.name,
        "uat_ids": list(uat_ids),
        "records": records_under_test(scenario),
        "environment": settings.bc_environment or settings.bc_environment_id,
        "company": settings.bc_company_name,
        "started_utc": started.astimezone(UTC).isoformat(timespec="seconds"),
        "seconds": round(seconds, 1),
        "result": status,
        "uat_checklist": coverage,
        "kind": "business_central_scenario",  # not a unit-test result
        "driver": "Playwright, headless, saved sign-in, no AI model",
        "api_verification": api,
        "defects_referenced": meta.get("defects_seen", meta.get("defects", [])),
        "steps": [asdict(s) for s in steps],
    }
    json_path = out_dir / f"{run_id}.json"
    json_path.write_text(json.dumps(summary, indent=2, default=str), "utf-8")

    lines = [
        f"# Scenario run: {scenario.name}",
        "",
        f"Scenario: {shown_scenario}",
        f"Run ID: {run_id}",
        f"PO: {', '.join(summary['records']) or '-'}",
        f"Environment: {summary['environment'] or '-'}",
        f"Company: {summary['company'] or '-'}",
        "",
        f"**Result: {status}**",
        f"Execution: {summary['seconds']} seconds",
        "",
        "A Business Central scenario result, not a unit-test count.",
        "",
        "| | |",
        "|---|---|",
        f"| Scenario | {shown_scenario} |",
        f"| Scenario id | `{scenario.id}` |",
        f"| Run ID | `{run_id}` |",
        f"| UAT IDs | {', '.join(map(str, uat_ids)) or '-'} |",
        f"| PO | {', '.join(summary['records']) or '-'} |",
        f"| Environment | {summary['environment'] or '-'} |",
        f"| Company | {summary['company'] or '-'} |",
        f"| Started (UTC) | {summary['started_utc']} |",
        f"| Execution | {summary['seconds']} seconds |",
        f"| Driver | {summary['driver']} |",
        f"| API verification | {api_line} |",
        f"| Defects referenced | {', '.join(map(str, summary['defects_referenced'])) or '-'} |",
        "",
    ]
    lines += ["## UAT checklist", ""]
    if coverage:
        lines += ["| Checklist line | Checked by | Result | Why not |", "|---|---|---|---|"]
        for c in coverage:
            lines.append(
                f"| {_cell(c['item'], limit=None)} | {c['checked_by'] or '-'} | "
                f"**{c['result']}** | {_cell(c.get('why', ''))} |"
            )
    else:
        lines.append(
            "No `uat_checklist` in the scenario metadata, so this run cannot show PASS for "
            "a UAT scenario: nothing maps its assertions to the document's expected results."
        )
    lines.append("")
    if api["checks"]:
        lines += [
            "## API checks",
            "",
            "| Step | Check | Expected | Actual | OK |",
            "|---|---|---|---|---|",
        ]
        for check in api["checks"]:
            ok = "yes" if check.get("ok") else "**no**"
            lines.append(
                f"| `{check.get('step')}` | {_cell(check.get('check'))} | "
                f"{_cell(check.get('expected'), limit=None)} | "
                f"{_cell(check.get('actual'), limit=None)} | {ok} |"
            )
        lines.append("")
    lines += [
        "## Steps",
        "",
        "| Step | Status | Time | Note |",
        "|---|---|---|---|",
    ]
    for s in steps:
        note = s.reason or s.error
        lines.append(f"| `{s.id}` {s.name} | **{s.status}** | {s.seconds:.1f} s | {_cell(note)} |")
    for s in steps:
        if s.status == NOT_RUN:
            continue
        lines += [
            "",
            f"### {s.id}: {s.status}",
            "",
            "| # | Action | ms | OK | Detail |",
            "|---|---|---|---|---|",
        ]
        checks: list[tuple[int, dict[str, Any]]] = []
        for i, a in enumerate(s.actions):
            ok = "yes" if a.get("ok") else "**no**"
            lines.append(
                f"| {i} | {a.get('type')} | {a.get('duration_ms', '')} | {ok} | "
                f"{_action_detail(a)} |"
            )
            checks += [(i, c) for c in a.get("checks") or []]
        if checks:
            lines += ["", "| # | Check | Expected | Actual | OK |", "|---|---|---|---|---|"]
            for i, c in checks:
                ok = "yes" if c.get("ok") else "**no**"
                lines.append(
                    f"| {i} | {_cell(c.get('check'))} | {_cell(c.get('expected'), limit=None)} | "
                    f"{_cell(c.get('actual'), limit=None)} | {ok} |"
                )
        if s.phase_timings_ms:
            lines += [
                "",
                "Timings (ms): " + ", ".join(f"{k} {v}" for k, v in s.phase_timings_ms.items()),
            ]
        if s.screenshots:
            lines += ["", "Screenshots: " + ", ".join(f"`{p}`" for p in s.screenshots)]
    md_path = out_dir / f"{run_id}.md"
    md_path.write_text("\n".join(lines) + "\n", "utf-8")
    return md_path, json_path
