"""Strict AL bridge response checks. Ambiguous bodies never become a pass."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from bc_ai_testing.core.write_failures import WriteFailureKind, WriteTransportError


@dataclass(frozen=True)
class AlBridgeVerdict:
    """A response whose fields are JSON booleans and do not contradict."""

    executed: bool
    passed: bool


def _require_json_bool(value: Any, field: str) -> bool:
    if type(value) is not bool:
        raise WriteTransportError(
            WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
            f"AL bridge field '{field}' must be a JSON boolean",
        )
    return value


def interpret_al_bridge_payload(data: Any) -> AlBridgeVerdict:
    """Accept only an object with exact booleans.

    Strings such as ``\"false\"``, numbers, missing fields, non-objects, and
    ``passed``/``success`` disagreements are ambiguous. The caller must leave
    the approval in flight and must not retry.
    """
    if type(data) is not dict:
        raise WriteTransportError(
            WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
            "AL bridge response must be a JSON object",
        )
    if "passed" not in data or "executed" not in data:
        raise WriteTransportError(
            WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
            "AL bridge response is missing passed or executed",
        )
    passed = _require_json_bool(data["passed"], "passed")
    executed = _require_json_bool(data["executed"], "executed")
    if "success" in data:
        success = _require_json_bool(data["success"], "success")
        if success is not passed:
            raise WriteTransportError(
                WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
                "AL bridge success contradicts passed",
            )
    if passed and not executed:
        raise WriteTransportError(
            WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
            "AL bridge reported passed without executed true",
        )
    return AlBridgeVerdict(executed=executed, passed=passed)
