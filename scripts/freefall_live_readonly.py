"""Live, read-only Freefall run against the configured BC sandbox.

    python scripts/freefall_live_readonly.py smoke
    python scripts/freefall_live_readonly.py run [--scenario PATH] [--observe-only]
    python scripts/freefall_live_readonly.py compare --report data/reports/run_X.json \
        --screen-text "0" --read-by claude --evidence data/screenshots/freefall/X.jpg

smoke    connect to Freefall MCP, list its tools, take one local capture.
run      execute a scenario through the real ExecutionEngine (safety gate,
         BLOCKED handling, hybrid verdict) and write the report under data/.
         --observe-only keeps only cu_open_url / cu_window_title / cu_observe,
         so no model is involved at all.
compare  record a reading of the screen made by a person or an agent and let the
         framework compare it with the API value stored in the run report.
         The reader should transcribe before looking at the API value.

Safeguards (the script refuses to run otherwise):
- every scenario step is read-only by PolicyEngine and uses bc_api or computer_use;
- TEST_ALLOW_POSTING / IRREVERSIBLE / DESTRUCTIVE are all false;
- the configured target is an allowlisted sandbox and BC_WEB_CLIENT_URL matches it;
- Freefall's model egress is forced to 'none' and no environment is passed to it
  beyond a short allowlist (no cloud keys, no FREEFALL_* safety overrides);
- BC values are not printed unless --show-values; the report keeps them locally.

Freefall: set FREEFALL_MCP_COMMAND or pass --freefall (path to freefall.exe).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import bc_ai_testing.core  # noqa: F401  (load order: avoids a pre-existing circular import)
from bc_ai_testing.adapters.freefall import guard
from bc_ai_testing.adapters.freefall.client import (
    FreefallClient,
    StdioTransport,
    build_child_env,
)
from bc_ai_testing.adapters.freefall.vision import as_decimal, parse_bc_number
from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.execution_engine import ExecutionEngine
from bc_ai_testing.core.hybrid_verdict import hybrid_verdict
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate
from bc_ai_testing.models.execution import TestRun
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType
from bc_ai_testing.models.verification import VerificationReport
from bc_ai_testing.reporting.generator import ReportGenerator
from bc_ai_testing.scenarios.loader import ScenarioLoader
from bc_ai_testing.storage.database import Database
from bc_ai_testing.storage.repository import TestRepository

DEFAULT_SCENARIO = Path("scenarios/inventory/item_visual_vs_api.yaml")
OBSERVE_ONLY = {"cu_open_url", "cu_window_title", "cu_observe"}
ALLOWED_ADAPTERS = {AdapterType.BC_API, AdapterType.COMPUTER_USE}


def fail(message: str) -> None:
    print(f"REFUSED: {message}", file=sys.stderr)
    raise SystemExit(2)


def live_settings(freefall: str | None) -> Settings:
    base = Settings()
    command = freefall or os.environ.get("FREEFALL_MCP_COMMAND") or base.freefall_mcp_command
    if not command or not Path(command).is_file():
        fail("Freefall not found: set FREEFALL_MCP_COMMAND or pass --freefall")
    if base.test_allow_posting or base.test_allow_irreversible or base.test_allow_destructive:
        fail("TEST_ALLOW_POSTING / IRREVERSIBLE / DESTRUCTIVE must all be false")
    settings = base.model_copy(
        update={
            "enable_computer_use": True,
            "freefall_mcp_command": command,
            "freefall_mcp_args": ["mcp"],
            "freefall_env_passthrough": [],
            "computer_use_model_egress": "none",
        }
    )
    try:  # sandbox allowlist, environment name in URL, company parameter
        guard.sandbox_page_url(settings, "item_list", None)
    except guard.Blocked as exc:
        fail(f"sandbox not verified: {exc}")
    return settings


async def smoke(args: argparse.Namespace) -> None:
    settings = live_settings(args.freefall)
    transport = StdioTransport(
        settings.freefall_mcp_command, ["mcp"], build_child_env([], allow_cloud_keys=False)
    )
    try:
        session = await transport._ensure()  # noqa: SLF001 - listing tools is diagnostic only
        tools = await session.list_tools()
        for tool in tools.tools:
            print("tool:", tool.name, list((tool.input_schema or {}).get("properties", {})))
        obs = await FreefallClient(transport).observe()
        folder = settings.data_dir / "screenshots" / "freefall"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"smoke_{datetime.now():%Y%m%d_%H%M%S}.jpg"
        path.write_bytes(base64.b64decode(obs.jpeg_b64))
        print("observe:", {"mode": obs.mode, "seq": obs.seq, "path": str(path)})
        if obs.acting_mode:
            fail(f"Freefall is in {obs.mode!r} mode; expected dry-run or guide")
    finally:
        await transport.aclose()


def plan_from_scenario(path: Path, settings: Settings, observe_only: bool) -> TestPlan:
    scenario = ScenarioLoader().load_file(path)
    policy = PolicyEngine(settings)
    steps: list[TestPlanStep] = []
    for order, s in enumerate(scenario.steps):
        if s.adapter not in ALLOWED_ADAPTERS:
            fail(f"step {s.id}: adapter {s.adapter.value} is not allowed in a live read-only run")
        if policy.step_is_mutating(s.operation, s.params):
            fail(f"step {s.id}: operation {s.operation.value} is not read-only")
        params = dict(s.params)
        if observe_only and s.adapter == AdapterType.COMPUTER_USE:
            params["actions"] = [
                a for a in params.get("actions", []) if a.get("type") in OBSERVE_ONLY
            ]
        steps.append(
            TestPlanStep(
                id=s.id,
                name=s.name,
                scenario_id=scenario.id,
                scenario_step_id=s.id,
                adapter=s.adapter,
                operation=s.operation,
                evidence_level=s.evidence_level,
                engine_id=s.engine_id,
                requires_approval=False,
                approved=False,
                params=params,
                assertions=s.assertions,
                order=order,
            )
        )
    return TestPlan(
        title=f"{scenario.name} (live, read-only{', observe-only' if observe_only else ''})",
        objective=scenario.description,
        natural_language_request=f"live run of {scenario.id}",
        scenario_ids=[scenario.id],
        steps=steps,
    )


async def run(args: argparse.Namespace) -> None:
    settings = live_settings(args.freefall)
    plan = plan_from_scenario(Path(args.scenario), settings, args.observe_only)
    repo = TestRepository(Database(settings.database_path))
    approvals = ApprovalManager(repo, settings=settings)
    engine = ExecutionEngine(approvals, safety_gate=SafetyGate(settings), settings=settings)
    started = datetime.now(UTC)
    result = await engine.execute(plan)
    run_record = TestRun(
        plan_id=plan.id,
        title=plan.title,
        status=result.status,
        step_results=result.steps,
        started_at=started,
        finished_at=datetime.now(UTC),
        natural_language_request=plan.natural_language_request,
    )
    paths = ReportGenerator(settings.reports_dir).generate(
        plan, run_record, VerificationReport(plan_id=plan.id, run_id=run_record.id)
    )
    print("status:", result.status.value)
    for step in result.steps:
        line = f"  {step.step_id}: {step.status.value}"
        if step.error:
            line += f" | {step.error[:200]}"
        print(line)
        for shot in step.screenshots:
            print("    evidence:", shot)
        if args.show_values:
            print("    output:", json.dumps(step.output, default=str)[:1000])
    print("verdict:", hybrid_verdict(plan.steps, result.steps)["labels"])
    print("report:", paths)


def compare(args: argparse.Namespace) -> None:
    report_path = Path(args.report)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    steps = {s["step_id"]: s for s in report["run"]["step_results"]}
    api = steps.get(args.api_step)
    if api is None or api.get("status") != "passed":
        fail(f"API step {args.api_step!r} is missing or did not pass in this report")
    value = api["output"]
    for part in args.path.split("."):
        value = value[int(part)] if isinstance(value, list) else value[part]
    evidence = Path(args.evidence)
    if not evidence.is_file():
        fail(f"evidence file not found: {evidence}")
    screen = parse_bc_number(args.screen_text, args.decimal_separator)
    expected = as_decimal(value)
    tolerance = as_decimal(args.tolerance) or 0
    if screen is None or expected is None:
        outcome = "unreadable"
    else:
        outcome = "pass" if abs(screen - expected) <= tolerance else "mismatch"
    reading = {
        "field": args.field,
        "screen_text": args.screen_text,
        "read_by": args.read_by,
        "evidence": str(evidence),
        "evidence_sha256": hashlib.sha256(evidence.read_bytes()).hexdigest(),
        "api_step": args.api_step,
        "api_path": args.path,
        "api_value": str(value),
        "tolerance": str(tolerance),
        "outcome": outcome,
        "decided_by": "framework",
        "note": args.note,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    label = {
        "pass": f"UI VALUE PASS (read by {args.read_by})",
        "mismatch": f"UI/API MISMATCH (read by {args.read_by})",
        "unreadable": f"UI VALUE UNREADABLE (read by {args.read_by})",
    }[outcome]
    reading["label"] = label
    report.setdefault("manual_readings", []).append(reading)
    report.setdefault("hybrid_verdict", {}).setdefault("recorded_readings", []).append(label)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md = report_path.with_suffix(".md")
    if md.is_file():
        with md.open("a", encoding="utf-8") as fh:
            fh.write(
                f"\n## Screen reading ({args.read_by})\n\n- Field: {args.field}\n"
                f"- Screen text: `{args.screen_text}` | API value: `{value}` | "
                f"Outcome (framework): `{outcome}`\n- Evidence: `{evidence}` "
                f"(sha256 {reading['evidence_sha256'][:12]})\n"
                + (f"- Note: {args.note}\n" if args.note else "")
            )
    print("outcome:", outcome, "|", label, "| recorded in", report_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--freefall", help="path to freefall.exe (default: FREEFALL_MCP_COMMAND)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("smoke")
    p_run = sub.add_parser("run")
    p_run.add_argument("--scenario", default=str(DEFAULT_SCENARIO))
    p_run.add_argument("--observe-only", action="store_true")
    p_run.add_argument("--show-values", action="store_true")
    p_cmp = sub.add_parser("compare")
    p_cmp.add_argument("--report", required=True)
    p_cmp.add_argument("--evidence", required=True)
    p_cmp.add_argument("--screen-text", required=True)
    p_cmp.add_argument("--read-by", required=True, choices=["human", "claude"])
    p_cmp.add_argument("--field", default="Inventory")
    p_cmp.add_argument("--api-step", default="read_item_api")
    p_cmp.add_argument("--path", default="value.0.inventory")
    p_cmp.add_argument("--decimal-separator", default=".", choices=[".", ","])
    p_cmp.add_argument("--tolerance", default="0")
    p_cmp.add_argument("--note", default="")
    args = parser.parse_args()
    if args.command == "compare":
        compare(args)
    else:
        asyncio.run(smoke(args) if args.command == "smoke" else run(args))


if __name__ == "__main__":
    main()
