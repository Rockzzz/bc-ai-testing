"""Command-line interface for local use and secret management."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from getpass import getpass

from bc_ai_testing import __version__
from bc_ai_testing.bc_ui.cli import add_ui_parser, run_ui
from bc_ai_testing.core.interactive_approval import InteractiveApprovalSession
from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.core.outcome_oracle import UnavailableOutcomeOracle
from bc_ai_testing.secrets.credential_store import CredentialStore


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bc-ai-testing",
        description="AI-powered Business Central Testing Framework",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    secrets = sub.add_parser("secrets", help="Manage secrets in Windows Credential Manager")
    secrets_sub = secrets.add_subparsers(dest="secrets_command", required=True)
    set_p = secrets_sub.add_parser(
        "set",
        help=(
            "Store a secret. Default: hidden getpass prompt (Ctrl+V often fails on Windows). "
            "Prefer --stdin so PowerShell paste works."
        ),
    )
    set_p.add_argument("name")
    set_p.add_argument(
        "--stdin",
        action="store_true",
        help=(
            "Read the secret from stdin (one line). Use with PowerShell Read-Host so paste works. "
            "Never pass the secret as a CLI argument."
        ),
    )
    get_p = secrets_sub.add_parser("get", help="Check whether a secret exists (does not print value)")
    get_p.add_argument("name")
    del_p = secrets_sub.add_parser("delete", help="Delete a secret")
    del_p.add_argument("name")

    scen = sub.add_parser("scenarios", help="List or show scenarios")
    scen_sub = scen.add_subparsers(dest="scenarios_command", required=True)
    list_p = scen_sub.add_parser("list", help="List scenarios")
    list_p.add_argument("--area")
    list_p.add_argument("--tag")
    list_p.add_argument("--query")
    show_p = scen_sub.add_parser("show", help="Show a scenario")
    show_p.add_argument("scenario_id")
    scen_sub.add_parser("reload", help="Reload scenario files")

    plan = sub.add_parser("plan", help="Create and manage test plans")
    plan_sub = plan.add_subparsers(dest="plan_command", required=True)
    create_p = plan_sub.add_parser("create", help="Create a plan from a request")
    create_p.add_argument("request")
    create_p.add_argument("--scenario-id", action="append", dest="scenario_ids")
    create_p.add_argument("--title")
    submit_p = plan_sub.add_parser("submit", help="Submit plan for approvals")
    submit_p.add_argument("plan_id")
    show_plan = plan_sub.add_parser("show", help="Show a plan")
    show_plan.add_argument("plan_id")

    appr = sub.add_parser("approvals", help="List or decide approvals")
    appr_sub = appr.add_subparsers(dest="approvals_command", required=True)
    list_a = appr_sub.add_parser("list", help="List pending approvals")
    list_a.add_argument("--plan-id")
    decide_a = appr_sub.add_parser(
        "decide",
        help="Interactively approve or reject (TTY + registered session + gate secret)",
    )
    decide_a.add_argument("request_id")
    decide_a.add_argument("--approve", action="store_true")
    decide_a.add_argument("--reject", action="store_true")
    decide_a.add_argument("--reason")
    resolve_a = appr_sub.add_parser(
        "resolve",
        help=(
            "Resolve an in-flight approval via an independent outcome oracle. "
            "Unrestricted --release is not available."
        ),
    )
    resolve_a.add_argument("request_id")
    resolve_a.add_argument(
        "--verify-and-consume",
        action="store_true",
        help="If the outcome oracle confirms EXECUTED, mark consumed",
    )
    resolve_a.add_argument(
        "--verify-and-release",
        action="store_true",
        help=(
            "If the outcome oracle confirms ABSENT, open an interactive session "
            "and release back to approved"
        ),
    )
    resolve_a.add_argument("--reason")

    discover = sub.add_parser(
        "discover",
        help=(
            "Read-only Business Central sandbox discovery "
            "(GET only — never writes; requires configured sandbox + keyring secret)"
        ),
    )
    discover.add_argument(
        "--output",
        help="Optional path to write the JSON discovery report (secrets already redacted)",
    )

    run = sub.add_parser("run", help="Execute an approved plan")
    run.add_argument("plan_id")

    history = sub.add_parser("history", help="Show recent runs")
    history.add_argument("--limit", type=int, default=20)

    show_run = sub.add_parser("show-run", help="Show a run")
    show_run.add_argument("run_id")

    add_ui_parser(sub)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "ui":
        return run_ui(args)

    if args.command == "secrets":
        store = CredentialStore()
        if args.secrets_command == "set":
            if getattr(args, "stdin", False):
                # One line from stdin — PowerShell paste works; do not echo.
                value = sys.stdin.readline().rstrip("\r\n")
            else:
                print(
                    "Note: Windows hidden prompts often block Ctrl+V. "
                    "If paste fails, re-run with --stdin (see docs).",
                    file=sys.stderr,
                )
                value = getpass(f"Value for '{args.name}': ")
            if not value.strip():
                print("Refusing to store an empty secret.", file=sys.stderr)
                return 1
            store.set_secret(args.name, value)
            print(
                f"Stored secret '{args.name}' in credential manager "
                f"(length={len(value)}; value not shown)."
            )
            return 0
        if args.secrets_command == "get":
            exists = store.get_secret(args.name) is not None
            length = len(store.get_secret(args.name) or "") if exists else 0
            print(json.dumps({"name": args.name, "exists": exists, "length": length}))
            return 0 if exists else 1
        if args.secrets_command == "delete":
            store.delete_secret(args.name)
            print(f"Deleted secret '{args.name}' (if it existed).")
            return 0

    if args.command == "discover":
        from pathlib import Path

        from bc_ai_testing.core.sandbox_discovery import SandboxDiscoveryService

        service = SandboxDiscoveryService()
        report = asyncio.run(service.discover())
        payload = report.to_safe_dict()
        _print_json(payload)
        if args.output:
            Path(args.output).write_text(
                json.dumps(payload, indent=2, default=str),
                encoding="utf-8",
            )
        return 0 if report.status.value == "success" else 1

    orch = TestOrchestrator()

    if args.command == "scenarios":
        if args.scenarios_command == "list":
            items = orch.list_scenarios(area=args.area, tag=args.tag, query=args.query)
            _print_json([i.model_dump(mode="json") for i in items])
            return 0
        if args.scenarios_command == "show":
            _print_json(orch.get_scenario(args.scenario_id).model_dump(mode="json"))
            return 0
        if args.scenarios_command == "reload":
            _print_json({"loaded": orch.reload_scenarios()})
            return 0

    if args.command == "plan":
        if args.plan_command == "create":
            plan = orch.create_plan_from_request(
                args.request,
                scenario_ids=args.scenario_ids,
                title=args.title,
            )
            _print_json(plan.model_dump(mode="json"))
            return 0
        if args.plan_command == "submit":
            _print_json(orch.submit_plan_for_approval(args.plan_id))
            return 0
        if args.plan_command == "show":
            _print_json(orch.get_plan(args.plan_id).model_dump(mode="json"))
            return 0

    if args.command == "approvals":
        if args.approvals_command == "list":
            pending = orch.list_pending_approvals(args.plan_id)
            _print_json([p.model_dump(mode="json") for p in pending])
            return 0
        if args.approvals_command == "decide":
            if args.approve == args.reject:
                parser.error("Specify exactly one of --approve or --reject")
            request = orch.approvals._repo.get_approval(args.request_id)  # noqa: SLF001
            if request is None:
                print(f"Unknown approval request: {args.request_id}", file=sys.stderr)
                return 1
            try:
                session = InteractiveApprovalSession(
                    registry=orch.approvals.sessions,
                    settings=orch.settings,
                )
                decision = session.build_decision(
                    request,
                    approved=bool(args.approve),
                    reason=args.reason,
                )
            except PermissionError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            _print_json(orch.decide_approval(decision).model_dump(mode="json"))
            return 0
        if args.approvals_command == "resolve":
            if args.verify_and_consume == args.verify_and_release:
                parser.error("Specify exactly one of --verify-and-consume or --verify-and-release")
            request = orch.approvals._repo.get_approval(args.request_id)  # noqa: SLF001
            if request is None:
                print(f"Unknown approval request: {args.request_id}", file=sys.stderr)
                return 1
            try:
                # Default production oracle refuses to invent outcomes.
                orch.approvals.set_outcome_oracle(UnavailableOutcomeOracle())
                human_session_id = None
                human_proof = None
                if args.verify_and_release:
                    session = InteractiveApprovalSession(
                        registry=orch.approvals.sessions,
                        settings=orch.settings,
                    )
                    decision = session.build_decision(
                        request,
                        approved=True,
                        reason=args.reason or "oracle-confirmed absent release",
                    )
                    human_session_id = decision.session_id
                    human_proof = decision.proof_token
                    decided_by = decision.decided_by
                else:
                    decided_by = "interactive-human"

                result = asyncio.run(
                    orch.approvals.resolve_in_flight(
                        args.request_id,
                        mark_consumed=True if args.verify_and_consume else False,
                        human_release_session_id=human_session_id,
                        human_release_proof=human_proof,
                        decided_by=decided_by,
                        reason=args.reason,
                    )
                )
            except (PermissionError, ValueError, KeyError, LookupError) as exc:
                print(str(exc), file=sys.stderr)
                return 1
            _print_json(result.model_dump(mode="json"))
            return 0

    if args.command == "run":
        run = asyncio.run(orch.execute_plan(args.plan_id))
        _print_json(run.model_dump(mode="json"))
        return 0 if run.status.value == "passed" else 1

    if args.command == "history":
        _print_json([r.model_dump(mode="json") for r in orch.list_runs(limit=args.limit)])
        return 0

    if args.command == "show-run":
        _print_json(orch.get_run(args.run_id).model_dump(mode="json"))
        return 0

    parser.error(f"Unhandled command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
