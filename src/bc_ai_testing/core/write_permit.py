"""Operation-bound, expiring, single-consumption write permits (P0.3/P0.4).

Permits are bound to operation fingerprint, adapter and target identity.
They expire, cannot be replayed after consumption, and cannot be reused across
adapters or after the issuing ``write_session`` ends.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterator

MUTATING_HTTP_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
DEFAULT_PERMIT_TTL_SECONDS = 120

_mutating_permit: ContextVar[WritePermitBinding | None] = ContextVar(
    "bc_ai_testing_mutating_permit",
    default=None,
)
_consumed_tokens: set[str] = set()
_consumed_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class WritePermitBinding:
    """Issued binding for one authorized write session."""

    token: str
    operation_fingerprint: str
    adapter: str
    tenant_id: str
    environment_id: str
    company_id: str
    issued_at: datetime
    expires_at: datetime

    def is_expired(self, now: datetime | None = None) -> bool:
        return (now or _now()) > self.expires_at


def issue_write_permit(
    *,
    token: str,
    operation_fingerprint: str,
    adapter: str,
    tenant_id: str,
    environment_id: str,
    company_id: str,
    ttl_seconds: int = DEFAULT_PERMIT_TTL_SECONDS,
) -> WritePermitBinding:
    now = _now()
    return WritePermitBinding(
        token=token,
        operation_fingerprint=operation_fingerprint,
        adapter=adapter,
        tenant_id=tenant_id,
        environment_id=environment_id,
        company_id=company_id,
        issued_at=now,
        expires_at=now + timedelta(seconds=max(5, ttl_seconds)),
    )


def current_mutating_permit() -> WritePermitBinding | None:
    return _mutating_permit.get()


def is_permit_consumed(token: str) -> bool:
    with _consumed_lock:
        return token in _consumed_tokens


def consume_write_permit(binding: WritePermitBinding) -> None:
    """Mark permit consumed so it cannot be replayed (concurrent-safe)."""
    if binding.is_expired():
        raise PermissionError("Write permit has expired and cannot be consumed")
    with _consumed_lock:
        if binding.token in _consumed_tokens:
            raise PermissionError(
                "Write permit already consumed — cannot be reused"
            )
        _consumed_tokens.add(binding.token)


def require_mutating_permit(
    method: str,
    *,
    adapter: str | None = None,
    operation_fingerprint: str | None = None,
    tenant_id: str | None = None,
    environment_id: str | None = None,
    company_id: str | None = None,
) -> WritePermitBinding | None:
    """Require an active, unexpired, unconsumed bound permit for mutating methods."""
    if method.upper() not in MUTATING_HTTP_METHODS:
        return None

    binding = _require_active_binding()
    _assert_binding_match(
        binding,
        adapter=adapter,
        operation_fingerprint=operation_fingerprint,
        tenant_id=tenant_id,
        environment_id=environment_id,
        company_id=company_id,
    )
    return binding


def require_write_permit(
    *,
    adapter: str,
    operation_fingerprint: str,
    tenant_id: str,
    environment_id: str,
    company_id: str,
) -> WritePermitBinding:
    """Require a permit bound to this exact operation and target (all adapters)."""
    binding = _require_active_binding()
    _assert_binding_match(
        binding,
        adapter=adapter,
        operation_fingerprint=operation_fingerprint,
        tenant_id=tenant_id,
        environment_id=environment_id,
        company_id=company_id,
    )
    return binding


def _require_active_binding() -> WritePermitBinding:
    binding = current_mutating_permit()
    if binding is None:
        raise PermissionError(
            "Mutating Business Central calls require an active SafetyGate write permit. "
            "Do not call adapters or HTTP clients directly for writes."
        )
    if binding.is_expired():
        raise PermissionError("Write permit has expired")
    if is_permit_consumed(binding.token):
        raise PermissionError("Write permit already consumed — cannot be reused")
    return binding


def _assert_binding_match(
    binding: WritePermitBinding,
    *,
    adapter: str | None,
    operation_fingerprint: str | None,
    tenant_id: str | None,
    environment_id: str | None,
    company_id: str | None,
) -> None:
    if adapter is not None and binding.adapter != adapter:
        raise PermissionError(
            f"Write permit adapter mismatch: issued for {binding.adapter!r}, "
            f"requested {adapter!r}"
        )
    if (
        operation_fingerprint is not None
        and binding.operation_fingerprint != operation_fingerprint
    ):
        raise PermissionError(
            "Write permit operation fingerprint mismatch — permit cannot be reused "
            "for a different operation or mutated payload"
        )
    if tenant_id is not None and binding.tenant_id != tenant_id:
        raise PermissionError("Write permit tenant binding mismatch")
    if environment_id is not None and binding.environment_id != environment_id:
        raise PermissionError("Write permit environment binding mismatch")
    if company_id is not None and binding.company_id != company_id:
        raise PermissionError("Write permit company binding mismatch")


@contextmanager
def mutating_permit(binding: WritePermitBinding) -> Iterator[WritePermitBinding]:
    if binding.is_expired():
        raise PermissionError("Cannot activate an expired write permit")
    if is_permit_consumed(binding.token):
        raise PermissionError("Cannot activate a consumed write permit")
    handle: Token = _mutating_permit.set(binding)
    try:
        yield binding
    finally:
        _mutating_permit.reset(handle)
        # End of write_session: permit is permanently consumed (no replay).
        with _consumed_lock:
            _consumed_tokens.add(binding.token)
