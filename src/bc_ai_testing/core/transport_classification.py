"""Decide whether a transport error proves the request never left the process.

Only a connection refusal with a definite socket error releases an approval.
Timeouts, resets, and connection errors that do not carry that proof stay
uncertain, including when a timeout is nested inside a connection error.
"""

from __future__ import annotations

import errno

from bc_ai_testing.core.write_failures import WriteFailureKind

# Linux ECONNREFUSED is 111. Windows reports the same condition as 10061.
_CONNECTION_REFUSED = frozenset({errno.ECONNREFUSED, 111, 10061})


def _walk(exc: BaseException | None, seen: set[int]) -> list[BaseException]:
    if exc is None or id(exc) in seen:
        return []
    seen.add(id(exc))
    found = [exc]
    nested = getattr(exc, "exceptions", None)
    if isinstance(nested, tuple):
        for inner in nested:
            if isinstance(inner, BaseException):
                found.extend(_walk(inner, seen))
    found.extend(_walk(exc.__cause__, seen))
    if exc.__context__ is not exc.__cause__:
        found.extend(_walk(exc.__context__, seen))
    return found


def _errno_of(exc: BaseException) -> set[int]:
    numbers: set[int] = set()
    for name in ("errno", "winerror"):
        value = getattr(exc, name, None)
        if isinstance(value, int):
            numbers.add(value)
    return numbers


def classify_transport_failure(exc: BaseException) -> WriteFailureKind:
    """Return the approval-recovery class for one transport exception.

    ``CONNECTION_NOT_ESTABLISHED`` is returned only when every discovered
    socket error is a connection refusal. A timeout anywhere in the chain
    is uncertain, and so is a connection error with no refusal code.
    """
    chain = _walk(exc, set())
    try:
        import httpx
    except ImportError:  # pragma: no cover - httpx is a project dependency
        return WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN

    if any(isinstance(item, httpx.TimeoutException) for item in chain):
        return WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN
    if not isinstance(exc, httpx.ConnectError):
        return WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN

    numbers: set[int] = set()
    for item in chain:
        numbers.update(_errno_of(item))
    if numbers and numbers <= _CONNECTION_REFUSED:
        return WriteFailureKind.CONNECTION_NOT_ESTABLISHED
    return WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN
