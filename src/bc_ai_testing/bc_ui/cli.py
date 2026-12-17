"""``bc-ai-testing ui ...``: helpers for people and agents driving the BC web client."""

from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path
from typing import Any

from bc_ai_testing.config.settings import Settings, get_settings

MCP_PROFILE_DIR = "data/.pw-mcp-profile"


def add_ui_parser(sub: Any) -> None:
    ui = sub.add_parser("ui", help="BC web client helpers (login, JS helper, page URLs)")
    ui_sub = ui.add_subparsers(dest="ui_command", required=True)

    ui_sub.add_parser(
        "login",
        help="Open a browser; you sign in to BC yourself; the session is saved for Playwright",
    )
    js = ui_sub.add_parser(
        "js", help="Print the JS helper (window.__bc) to paste into a browser tool"
    )
    js.add_argument("--full", action="store_true", help="With comments (default: compact)")

    url = ui_sub.add_parser("url", help="Print a URL that opens a BC page filtered to one record")
    url.add_argument("page", help="Page ID or alias from bc_ui/pages.yaml, e.g. purchase_order")
    url.add_argument(
        "--filter",
        "-f",
        action="append",
        default=[],
        metavar="FIELD=VALUE",
        help='Repeatable, e.g. -f "No.=26KPO0505"',
    )

    ui_sub.add_parser("pages", help="List the page aliases in bc_ui/pages.yaml")

    run = ui_sub.add_parser(
        "run",
        help="Run a scenario's read-only UI and API steps (no approval); prints timings",
    )
    run.add_argument("scenario", help="Scenario YAML path or scenario id")
    run.add_argument("--step", action="append", default=[], help="Only these step ids")
    run.add_argument("--headed", action="store_true", help="Show the browser")


def run_ui(args: argparse.Namespace, settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    cmd = args.ui_command
    if cmd == "js":
        from bc_ai_testing.bc_ui.js import helpers_js, helpers_js_min

        print(helpers_js() if args.full else helpers_js_min())
        return 0
    if cmd == "url":
        from bc_ai_testing.bc_ui.registry import resolve_page
        from bc_ai_testing.bc_ui.urls import page_url

        filters: dict[str, str] = {}
        for item in args.filter:
            field, sep, value = item.partition("=")
            if not sep:
                raise SystemExit(f"--filter must be FIELD=VALUE, got {item!r}")
            filters[field.strip()] = value.strip()
        print(page_url(settings.bc_web_client_url, resolve_page(args.page), filters))
        return 0
    if cmd == "pages":
        from bc_ai_testing.bc_ui.registry import pages

        print(json.dumps(pages(), indent=2))
        return 0
    if cmd == "login":
        return asyncio.run(_login(settings))
    if cmd == "run":
        if args.headed:
            settings = settings.model_copy(update={"bc_playwright_headless": False})
        return asyncio.run(_run_readonly(settings, args.scenario, list(args.step)))
    raise SystemExit(f"unknown ui command {cmd!r}")


async def _login(settings: Settings) -> int:
    """Headed browser. The person signs in; nothing here reads or types credentials."""
    from bc_ai_testing.bc_ui.auth import record_state_key, state_path

    if not settings.bc_web_client_url:
        print("Set BC_WEB_CLIENT_URL in .env first (the sandbox web client URL with ?company=).")
        return 2
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        print("Install Playwright: pip install -e '.[playwright]' && playwright install chromium")
        return 2

    path = state_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Same Edge profile as the Playwright MCP server (.mcp.json), so one sign-in serves both.
    # Close any MCP browser window first: a profile can be open in one browser only.
    profile = Path(MCP_PROFILE_DIR)
    profile.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            str(profile), channel="msedge", headless=False, viewport={"width": 1440, "height": 900}
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(settings.bc_web_client_url)
        print("Sign in to Business Central in the browser window (skipped if already signed in).")
        print("Waiting until the BC web client has loaded (up to 5 minutes)...")
        await page.wait_for_url("**businesscentral.dynamics.com/**", timeout=300_000)
        await (
            page.frame_locator("iframe")
            .first.locator("[role=grid], .ms-nav-edit-control-container, [role=menubar]")
            .first.wait_for(timeout=300_000)
        )
        await context.storage_state(path=str(path))
        record_state_key(settings, path)
        await context.close()
    print(f"Saved signed-in state to {path} (git-ignored; delete it to sign out).")
    return 0


def _load_scenario(ref: str) -> Any:
    from bc_ai_testing.scenarios.loader import ScenarioLoader

    loader = ScenarioLoader()
    path = Path(ref)
    if path.suffix in {".yaml", ".yml", ".json"} and path.exists():
        return loader.load_file(path)
    for candidate in sorted(Path("scenarios").rglob("*.y*ml")):
        scenario = loader.load_file(candidate)
        if scenario.id == ref:
            return scenario
    raise SystemExit(f"scenario not found: {ref}")


def _plan_step(scenario: Any, step: Any) -> tuple[Any, Any]:
    from bc_ai_testing.models.plan import TestPlan, TestPlanStep

    planned = TestPlanStep(
        id=step.id,
        name=step.name,
        adapter=step.adapter,
        operation=step.operation,
        requires_approval=False,
        params=step.params,
        assertions=list(step.assertions),
        scenario_id=scenario.id,
    )
    plan = TestPlan(
        title=scenario.name,
        objective="read-only scenario run",
        natural_language_request=f"ui run {scenario.id}",
        steps=[planned],
    )
    return planned, plan


def _print_step(
    record_id: str, status: str, seconds: float, error: str, actions: list[dict[str, Any]]
) -> None:
    print(f"- {record_id}: {status} in {seconds:.1f}s" + (f": {error}" if error else ""))
    for action in actions:
        detail = {
            k: v
            for k, v in action.items()
            if k not in {"type", "ok", "duration_ms", "checks"}
        }
        print(
            f"    {action.get('type', ''):<16} {action.get('duration_ms', 0):>6} ms  "
            f"{json.dumps(detail, default=str)[:300]}"
        )
        for check in action.get("checks") or []:
            mark = "ok" if check.get("ok") else "FAIL"
            print(
                f"      {mark} {check.get('check')}: "
                f"expected {check.get('expected')!r} actual {check.get('actual')!r}"
            )


async def _run_api_step(settings: Settings, scenario: Any, step: Any) -> Any:
    """Read-only API query. Each assertion is stored as expected versus actual."""
    from bc_ai_testing.adapters.base import AdapterContext
    from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
    from bc_ai_testing.bc_ui.report import FAIL, PASS, StepRecord
    from bc_ai_testing.core.safety_gate import SafetyGate
    from bc_ai_testing.core.verification_engine import VerificationEngine
    from bc_ai_testing.models.verification import AssertionOutcome

    planned, plan = _plan_step(scenario, step)
    adapter = BcApiAdapter(safety_gate=SafetyGate(settings=settings))
    t0 = time.perf_counter()
    result = await adapter.execute(planned, AdapterContext(plan=plan))
    secs = time.perf_counter() - t0
    output = result.output if isinstance(result.output, dict) else {}
    checks: list[dict[str, Any]] = []
    if result.success:
        for item in VerificationEngine().evaluate_step(planned, output):
            checks.append(
                {
                    "check": item.name,
                    "path": item.path,
                    "operator": item.operator,
                    "expected": item.expected,
                    "actual": item.actual,
                    "ok": item.outcome == AssertionOutcome.PASSED,
                    "message": item.message or "",
                }
            )
    failed = [c for c in checks if not c["ok"]]
    error = result.error or ""
    if result.success and failed:
        error = "; ".join(
            f"{c['check']}: expected {c['expected']!r}, got {c['actual']!r}" for c in failed
        )
    ok = result.success and not failed
    action = {
        "type": "bc_api",
        "ok": ok,
        "duration_ms": max(0, int(secs * 1000)),
        "checks": checks,
    }
    if error:
        action["error"] = error
    record = StepRecord(
        step.id,
        step.name,
        PASS if ok else FAIL,
        seconds=round(secs, 1),
        error=error,
        actions=[action],
    )
    _print_step(step.id, record.status, secs, error, record.actions)
    return record


async def _run_readonly(settings: Settings, ref: str, only: list[str]) -> int:
    """Run read-only UI and API steps. Steps that change data are skipped, never run."""
    from datetime import datetime

    from bc_ai_testing.adapters.base import AdapterContext
    from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
    from bc_ai_testing.bc_ui.auth import usable_state
    from bc_ai_testing.bc_ui.report import (
        FAIL,
        NOT_RUN,
        PASS,
        StepRecord,
        overall_status,
        write_run_report,
    )
    from bc_ai_testing.core.policy_engine import PolicyEngine
    from bc_ai_testing.core.safety_gate import SafetyGate
    from bc_ai_testing.models.scenario import AdapterType

    scenario = _load_scenario(ref)
    policy = PolicyEngine(settings)
    steps = [s for s in scenario.steps if not only or s.id in only]
    needs_browser = any(
        s.adapter == AdapterType.PLAYWRIGHT and not policy.step_is_mutating(s.operation, s.params)
        for s in steps
    )
    if needs_browser and usable_state(settings) is None:
        print("No saved sign-in for this environment. Run: bc-ai-testing ui login")
        return 2

    adapter = PlaywrightAdapter(settings=settings, safety_gate=SafetyGate(settings=settings))
    records: list[StepRecord] = []
    started_at = datetime.now().astimezone()
    started = time.perf_counter()
    for s in steps:
        if policy.step_is_mutating(s.operation, s.params):
            reason = "changes data: run it through plan create/submit/run"
            records.append(StepRecord(s.id, s.name, NOT_RUN, reason=reason))
            print(f"- {s.id}: NOT RUN ({reason})")
            continue
        if s.adapter == AdapterType.BC_API:
            records.append(await _run_api_step(settings, scenario, s))
            continue
        if s.adapter != AdapterType.PLAYWRIGHT:
            reason = f"adapter {s.adapter.value}: not run by ui run"
            records.append(StepRecord(s.id, s.name, NOT_RUN, reason=reason))
            print(f"- {s.id}: NOT RUN ({reason})")
            continue
        planned, plan = _plan_step(scenario, s)
        t0 = time.perf_counter()
        result = await adapter.execute(planned, AdapterContext(plan=plan))
        secs = time.perf_counter() - t0
        output = result.output or {}
        actions = list(output.get("action_results") or [])
        timings = output.get("phase_timings_ms") or result.phase_timings_ms or {}
        record = StepRecord(
            s.id,
            s.name,
            PASS if result.success else FAIL,
            seconds=round(secs, 1),
            error=result.error or "",
            actions=actions,
            phase_timings_ms=dict(timings),
            screenshots=[str(x) for x in result.screenshots or []],
        )
        records.append(record)
        _print_step(s.id, record.status, secs, record.error, actions)
        if timings:
            print(f"    phases: {json.dumps(timings)}")
    total = time.perf_counter() - started
    md, js = write_run_report(scenario, settings, records, started_at, total)
    status = overall_status(records)
    payload = json.loads(js.read_text("utf-8"))
    print(f"run {payload['run_id']}: {status} in {total:.1f}s")
    print(f"report: {md}\n        {js}")
    return 1 if status == FAIL else 0
