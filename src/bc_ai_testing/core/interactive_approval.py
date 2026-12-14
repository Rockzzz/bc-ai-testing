"""Interactive human approval with registered single-use sessions (P0.2 C1).

TTY + gate secret + challenge open a *registered* session. ``ApprovalManager.decide``
accepts only proofs that match a registered, unconsumed session bound to the
operation fingerprint and target identity. ``source_channel`` / ``decided_by``
are audit labels only — never proof of human identity.

A TTY check alone does not prove human identity; the trusted boundary is the
registered session record plus the gate secret held outside the agent process.
"""

from __future__ import annotations

import getpass
import hmac
import sys
from collections.abc import Callable
from typing import TextIO

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.core.approval_session import (
    InteractiveSessionRecord,
    InteractiveSessionRegistry,
    challenge_phrase,
    compute_session_proof,
)
from bc_ai_testing.models.approval import ApprovalDecision, ApprovalRequest
from bc_ai_testing.secrets.credential_store import CredentialStore

__all__ = [
    "InteractiveApprovalSession",
    "build_proof_for_session",
    "challenge_phrase",
    "compute_session_proof",
    "require_interactive_tty",
]


def require_interactive_tty(
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> None:
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    if not getattr(in_stream, "isatty", lambda: False)() or not getattr(
        out_stream, "isatty", lambda: False
    )():
        raise PermissionError(
            "Human approval requires an interactive terminal (TTY). "
            "Non-interactive shells, pipes, and AI agent tool invocations are rejected."
        )


class InteractiveApprovalSession:
    """Opens a server-side session and collects human attestation."""

    def __init__(
        self,
        registry: InteractiveSessionRegistry | None = None,
        settings: Settings | None = None,
        credentials: CredentialStore | None = None,
        *,
        stdin: TextIO | None = None,
        stdout: TextIO | None = None,
        getpass_fn: Callable[[str], str] | None = None,
        input_fn: Callable[[str], str] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._registry = registry or InteractiveSessionRegistry(
            self._settings.data_dir / "interactive_sessions.db"
        )
        self._credentials = credentials or CredentialStore(self._settings)
        self._stdin = stdin or sys.stdin
        self._stdout = stdout or sys.stdout
        self._getpass = getpass_fn or getpass.getpass
        self._input = input_fn or input

    def build_decision(
        self,
        request: ApprovalRequest,
        *,
        approved: bool,
        reason: str | None = None,
    ) -> ApprovalDecision:
        require_interactive_tty(self._stdin, self._stdout)
        secret_name = self._settings.approval_gate_secret_name
        try:
            stored = self._credentials.require_secret(secret_name)
        except LookupError as exc:
            raise PermissionError(
                f"Approval gate secret '{secret_name}' is not set. "
                f"A human must store it once with: "
                f"bc-ai-testing secrets set {secret_name}"
            ) from exc

        record = self._registry.create_session(
            request,
            approved_intent=approved,
            ttl_seconds=min(900, self._settings.approval_ttl_seconds),
        )
        phrase = challenge_phrase(record.session_id, record.nonce)

        self._stdout.write("\n=== Human approval required (session-bound) ===\n")
        self._stdout.write(f"Session : {record.session_id}\n")
        self._stdout.write(f"Request : {request.id}\n")
        self._stdout.write(f"Step    : {request.step_id}\n")
        self._stdout.write(f"Operation: {request.operation.value}\n")
        operation_risk = request.details.get("operation_risk", request.risk_level)
        self._stdout.write(f"Risk    : {operation_risk} ({request.risk_level})\n")
        self._stdout.write(f"Summary : {request.summary}\n")
        self._stdout.write(
            f"Target  : tenant={request.tenant_id} env={request.environment_id} "
            f"company={request.company_id}\n"
        )
        self._stdout.write(f"Fingerprint: {request.operation_fingerprint[:16]}…\n")
        self._stdout.write(
            "This challenge is single-use and bound to the operation above.\n"
            "An AI agent must not complete this prompt on your behalf.\n"
            "TTY alone does not prove human identity — the registered session does.\n\n"
        )
        self._stdout.flush()

        entered_secret = self._getpass("Approval gate secret (input hidden): ")
        if not hmac.compare_digest(entered_secret, stored):
            raise PermissionError("Approval gate secret mismatch — decision rejected")

        typed = self._input(f'Type exactly "{phrase}" to confirm: ').strip()
        if typed != phrase:
            raise PermissionError("Approval challenge mismatch — decision rejected")

        try:
            decided_by = getpass.getuser()
        except Exception:  # noqa: BLE001
            decided_by = "interactive-human"

        proof = compute_session_proof(
            gate_secret=stored,
            session_id=record.session_id,
            request_id=record.request_id,
            nonce=record.nonce,
            operation_fingerprint=record.operation_fingerprint,
            tenant_id=record.tenant_id,
            environment_id=record.environment_id,
            company_id=record.company_id,
            approved=approved,
            expires_at=record.expires_at,
        )
        return ApprovalDecision(
            request_id=request.id,
            approved=approved,
            session_id=record.session_id,
            proof_token=proof,
            decided_by=decided_by,
            reason=reason,
            source_channel="interactive-cli",
        )


def build_proof_for_session(
    record: InteractiveSessionRecord,
    gate_secret: str,
    *,
    approved: bool,
) -> str:
    """Helper for tests that already hold a registered session."""
    return compute_session_proof(
        gate_secret=gate_secret,
        session_id=record.session_id,
        request_id=record.request_id,
        nonce=record.nonce,
        operation_fingerprint=record.operation_fingerprint,
        tenant_id=record.tenant_id,
        environment_id=record.environment_id,
        company_id=record.company_id,
        approved=approved,
        expires_at=record.expires_at,
    )
