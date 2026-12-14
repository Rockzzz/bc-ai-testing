"""Fail-closed reading of Business Central Test Toolkit and ``al runtests`` output.

The JSON shape follows the published ``al runtests`` result:
``data.passed``, ``data.failed``, ``data.skipped``, and ``data.results``
rows with ``codeunitId``, ``methodName``, ``status``, and ``durationMs``.
This module does not publish an app and does not call Business Central.
A toolkit result is never a business-outcome pass.
"""

from __future__ import annotations

from typing import Any

ISOLATING_RUNNER = 130450
NON_ISOLATING_RUNNER = 130451
_AL_RUNTESTS_WAVES = frozenset({"2026-wave-2"})
_PASSING_STATUS = "Passed"
_ROW_FIELDS = ("codeunitId", "methodName", "status", "durationMs")


def _absent(reason: str, engine_status: str = "blocked") -> dict[str, object]:
    return {
        "success": False,
        "engine_status": engine_status,
        "business_verification": "absent",
        "clean_pass": False,
        "reason": reason,
    }


def is_business_outcome(judgement: dict[str, object]) -> bool:
    """Toolkit output cannot satisfy a business outcome."""
    return False


def parse_al_runtests_document(
    document: Any,
    *,
    expected: dict[str, Any],
    exit_code: int | None,
    environment_type: str = "Sandbox",
    runner_codeunit: int | None = ISOLATING_RUNNER,
    isolation_known: bool = True,
    bc_wave: str | None = "2026-wave-2",
    use_al_runtests: bool = True,
    allow_posting: bool = False,
) -> dict[str, object]:
    """Read one runner document. Counts, rows, and identity must agree."""
    gate = judge_test_toolkit(
        environment_type=environment_type,
        runner_codeunit=runner_codeunit,
        isolation_known=isolation_known,
        bc_wave=bc_wave,
        exit_code=0 if exit_code is None else exit_code,
        passed=1,
        use_al_runtests=use_al_runtests,
        allow_posting=allow_posting,
    )
    if not gate.get("clean_pass"):
        gate["business_verification"] = "absent"
        gate["success"] = False
        gate["clean_pass"] = False
        return gate
    if exit_code is None:
        return _absent("missing_results", "not_run")
    if not isinstance(document, dict):
        return _absent("missing_results", "not_run")
    data = document.get("data")
    if not isinstance(data, dict) or "results" not in data or data.get("results") is None:
        return _absent("missing_results", "not_run")
    results = data.get("results")
    if not isinstance(results, list) or not results:
        return _absent("missing_results", "not_run")

    parsed: list[dict[str, Any]] = []
    for row in results:
        if not isinstance(row, dict) or any(field not in row for field in _ROW_FIELDS):
            return _absent("incomplete_results", "not_run")
        if not isinstance(row["codeunitId"], int) or not isinstance(row["methodName"], str):
            return _absent("incomplete_results", "not_run")
        if not isinstance(row["status"], str) or not isinstance(row["durationMs"], int):
            return _absent("incomplete_results", "not_run")
        if not row["methodName"]:
            return _absent("incomplete_results", "not_run")
        parsed.append(row)

    passed_rows = sum(1 for row in parsed if row["status"] == _PASSING_STATUS)
    failed_rows = sum(1 for row in parsed if row["status"] == "Failed")
    skipped_rows = sum(1 for row in parsed if row["status"] == "Skipped")
    other_rows = len(parsed) - passed_rows - failed_rows - skipped_rows
    if other_rows:
        return _absent("incomplete_results", "not_run")
    for name, actual in (
        ("passed", passed_rows),
        ("failed", failed_rows),
        ("skipped", skipped_rows),
    ):
        if data.get(name) != actual:
            return _absent("incomplete_results", "not_run")

    identity = _identity_problem(data, parsed, expected)
    if identity is not None:
        return _absent(identity, "failed")

    if skipped_rows > 0:
        return _absent("skipped_tests_are_not_a_complete_pass", "not_run")
    if failed_rows > 0 or exit_code != 0:
        return _absent("toolkit_failed", "failed")
    if passed_rows <= 0:
        return _absent("no_tests_ran", "not_run")
    return {
        "success": True,
        "engine_status": "passed",
        "business_verification": "absent",
        "clean_pass": True,
        "reason": "isolating_runner_passed",
        "results": parsed,
    }


def _identity_problem(
    data: dict[str, Any], rows: list[dict[str, Any]], expected: dict[str, Any]
) -> str | None:
    codeunit_id = expected.get("codeunit_id")
    method_name = expected.get("method_name")
    if not isinstance(codeunit_id, int):
        return "identity_mismatch"
    if any(row["codeunitId"] != codeunit_id for row in rows):
        return "identity_mismatch"
    if method_name is not None:
        if not isinstance(method_name, str) or any(row["methodName"] != method_name for row in rows):
            return "identity_mismatch"
    for source_key, data_key in (("company_name", "companyName"), ("test_run_id", "testRunId")):
        if source_key not in expected:
            continue
        if data.get(data_key) != expected[source_key]:
            return "identity_mismatch"
    return None


def judge_test_toolkit(
    *,
    environment_type: str,
    runner_codeunit: int | None,
    isolation_known: bool,
    bc_wave: str | None,
    exit_code: int | None,
    passed: int = 0,
    failed: int = 0,
    skipped: int = 0,
    use_al_runtests: bool = False,
    allow_posting: bool = False,
) -> dict[str, object]:
    """Return an engine reading. Skipped tests and unknown isolation are not passes."""
    base: dict[str, object] = {
        "success": False,
        "engine_status": "blocked",
        "business_verification": "absent",
        "clean_pass": False,
    }
    if environment_type != "Sandbox":
        base["reason"] = "environment_not_sandbox"
        return base
    if not isolation_known or runner_codeunit is None:
        base["reason"] = "isolation_unknown"
        return base
    if runner_codeunit == NON_ISOLATING_RUNNER and not allow_posting:
        base["reason"] = "non_isolating_runner_refused"
        return base
    if runner_codeunit != ISOLATING_RUNNER:
        base["reason"] = "runner_not_isolating"
        return base
    if use_al_runtests and bc_wave not in _AL_RUNTESTS_WAVES:
        base["engine_status"] = "not_run"
        base["reason"] = "al_runtests_wave_unconfirmed"
        return base
    if exit_code is None:
        base["engine_status"] = "not_run"
        base["reason"] = "toolkit_not_executed"
        return base
    if failed > 0 or exit_code != 0:
        base["engine_status"] = "failed"
        base["reason"] = "toolkit_failed"
        return base
    if skipped > 0:
        base["engine_status"] = "not_run"
        base["reason"] = "skipped_tests_are_not_a_complete_pass"
        return base
    if passed <= 0:
        base["engine_status"] = "not_run"
        base["reason"] = "no_tests_ran"
        return base
    return {
        "success": True,
        "engine_status": "passed",
        "business_verification": "absent",
        "clean_pass": True,
        "reason": "isolating_runner_passed",
    }
