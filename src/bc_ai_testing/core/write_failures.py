"""Typed write-failure categories for approval release decisions (P0.2 C3)."""

from __future__ import annotations

from enum import StrEnum


class WriteFailureKind(StrEnum):
    """Explicit transport/lifecycle failure classes — never inferred from message text."""

    # Gate/policy rejected before any network attempt
    PRE_FLIGHT_REJECTED = "pre_flight_rejected"
    # Local/client could not open a connection; request bytes never left the process
    CONNECTION_NOT_ESTABLISHED = "connection_not_established"
    # Request may have been transmitted; outcome unknown (timeout, drop, reset)
    REQUEST_SENT_OUTCOME_UNKNOWN = "request_sent_outcome_unknown"
    # A response was received (including BC business errors) — mutation may have occurred
    RESPONSE_RECEIVED = "response_received"


class WriteTransportError(Exception):
    """Adapter/transport error carrying an explicit failure kind."""

    def __init__(self, kind: WriteFailureKind, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def may_auto_release(kind: WriteFailureKind) -> bool:
    """Only these kinds prove BC was never reached."""
    return kind in {
        WriteFailureKind.PRE_FLIGHT_REJECTED,
        WriteFailureKind.CONNECTION_NOT_ESTABLISHED,
    }
