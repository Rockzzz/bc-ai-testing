"""Translate AL Runner v3 results. The binary is operator-installed, not vendored."""

from __future__ import annotations


def build_al_runner_command(binary: str, project: str, extra: list[str] | None = None) -> list[str]:
    """Build an ``al-runner test`` command. ``--allow-not-run`` is rejected."""
    extra = list(extra or [])
    if any(part == "--allow-not-run" for part in extra):
        raise ValueError("AL Runner must not be invoked with --allow-not-run")
    return [binary, "test", "--project", project, *extra]


def read_al_runner_summary(stdout: str) -> dict[str, int] | None:
    """Read flagged and not-run counts. Unreadable output is not a pass."""
    import json

    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    summary: dict[str, int] = {}
    for key in ("passed", "flagged_passes", "not_run"):
        value = payload.get(key)
        if type(value) is not int or value < 0:
            return None
        summary[key] = value
    return summary


def classify_al_runner_process(exit_code: int, stdout: str) -> dict[str, object]:
    """Classify a finished process. Exit 0 without a summary is not a clean pass."""
    summary = read_al_runner_summary(stdout)
    if summary is None:
        return {
            "success": False,
            "engine_status": "unknown" if exit_code == 0 else "failed",
            "business_verification": "absent",
            "clean_pass": False,
        }
    classified = classify_al_runner_exit(
        exit_code,
        flagged_passes=summary["flagged_passes"],
        not_run=summary["not_run"],
    )
    if classified["clean_pass"] and summary["passed"] <= 0:
        classified = dict(classified)
        classified["success"] = False
        classified["clean_pass"] = False
        classified["engine_status"] = "not_run"
    classified["business_verification"] = "absent"
    return classified


def classify_al_runner_exit(
    exit_code: int, *, flagged_passes: int = 0, not_run: int = 0
) -> dict[str, object]:
    """Map a process result onto the shared contract. Exit 0 is not always a pass."""
    if exit_code == 7 or not_run > 0:
        return {
            "success": False,
            "engine_status": "not_run",
            "business_verification": "absent",
            "clean_pass": False,
        }
    if exit_code == 0 and flagged_passes > 0:
        return {
            "success": False,
            "engine_status": "passed_flagged",
            "business_verification": "absent",
            "clean_pass": False,
        }
    if exit_code == 0 and flagged_passes == 0 and not_run == 0:
        return {
            "success": True,
            "engine_status": "passed",
            "business_verification": "absent",
            "clean_pass": True,
        }
    return {
        "success": False,
        "engine_status": "failed",
        "business_verification": "absent",
        "clean_pass": False,
    }
