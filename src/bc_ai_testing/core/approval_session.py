"""Server-side interactive approval session registry (P0.2 C1).

A valid HMAC alone is insufficient. Approvals must reference a registered,
single-use session nonce bound to the operation fingerprint and target identity.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from bc_ai_testing.models.approval import ApprovalRequest

SESSION_SCHEMA = """
CREATE TABLE IF NOT EXISTS interactive_approval_sessions (
    session_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    nonce TEXT NOT NULL UNIQUE,
    operation_fingerprint TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    environment_id TEXT NOT NULL,
    company_id TEXT NOT NULL,
    approved_intent INTEGER NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_iap_sessions_request
    ON interactive_approval_sessions(request_id);
"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _canon(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def compute_session_proof(
    *,
    gate_secret: str,
    session_id: str,
    request_id: str,
    nonce: str,
    operation_fingerprint: str,
    tenant_id: str,
    environment_id: str,
    company_id: str,
    approved: bool,
    expires_at: datetime,
) -> str:
    material = _canon(
        {
            "session_id": session_id,
            "request_id": request_id,
            "nonce": nonce,
            "operation_fingerprint": operation_fingerprint,
            "tenant_id": tenant_id,
            "environment_id": environment_id,
            "company_id": company_id,
            "approved": bool(approved),
            "expires_at": expires_at.astimezone(timezone.utc).isoformat(),
        }
    )
    return hmac.new(
        gate_secret.encode("utf-8"),
        material.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def challenge_phrase(session_id: str, nonce: str) -> str:
    return f"APPROVE {session_id.replace('-', '')[:8].lower()}-{nonce[:8].lower()}"


@dataclass(frozen=True)
class InteractiveSessionRecord:
    session_id: str
    request_id: str
    nonce: str
    operation_fingerprint: str
    tenant_id: str
    environment_id: str
    company_id: str
    approved_intent: bool
    expires_at: datetime
    consumed_at: datetime | None
    created_at: datetime

    @property
    def is_consumed(self) -> bool:
        return self.consumed_at is not None

    @property
    def is_expired(self) -> bool:
        return _now() > self.expires_at


class InteractiveSessionRegistry:
    """Persisted single-use interactive approval sessions."""

    def __init__(self, database_path: Path) -> None:
        self._path = database_path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout=5000")
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.OperationalError:
            # Another process may hold the lock briefly during WAL init — fail closed later
            pass
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.executescript(SESSION_SCHEMA)
            conn.commit()

    def create_session(
        self,
        request: ApprovalRequest,
        *,
        approved_intent: bool,
        ttl_seconds: int,
    ) -> InteractiveSessionRecord:
        if not request.operation_fingerprint:
            raise PermissionError("Cannot open interactive session without operation fingerprint")
        now = _now()
        session_id = str(secrets.token_hex(16))
        nonce = secrets.token_hex(32)
        expires_at = now + timedelta(seconds=max(60, ttl_seconds))
        record = InteractiveSessionRecord(
            session_id=session_id,
            request_id=request.id,
            nonce=nonce,
            operation_fingerprint=request.operation_fingerprint,
            tenant_id=request.tenant_id,
            environment_id=request.environment_id,
            company_id=request.company_id,
            approved_intent=approved_intent,
            expires_at=expires_at,
            consumed_at=None,
            created_at=now,
        )
        payload = {
            "session_id": record.session_id,
            "request_id": record.request_id,
            "nonce": record.nonce,
            "operation_fingerprint": record.operation_fingerprint,
            "tenant_id": record.tenant_id,
            "environment_id": record.environment_id,
            "company_id": record.company_id,
            "approved_intent": record.approved_intent,
            "expires_at": record.expires_at.isoformat(),
            "consumed_at": None,
            "created_at": record.created_at.isoformat(),
        }
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO interactive_approval_sessions (
                    session_id, request_id, nonce, operation_fingerprint,
                    tenant_id, environment_id, company_id, approved_intent,
                    expires_at, consumed_at, created_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    record.session_id,
                    record.request_id,
                    record.nonce,
                    record.operation_fingerprint,
                    record.tenant_id,
                    record.environment_id,
                    record.company_id,
                    int(record.approved_intent),
                    record.expires_at.isoformat(),
                    record.created_at.isoformat(),
                    json.dumps(payload),
                ),
            )
            conn.commit()
        return record

    def get(self, session_id: str) -> InteractiveSessionRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM interactive_approval_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    def consume_atomically(
        self,
        session_id: str,
        *,
        expected_request_id: str,
        expected_fingerprint: str,
        expected_tenant: str,
        expected_environment: str,
        expected_company: str,
        expected_approved: bool,
    ) -> InteractiveSessionRecord:
        """Validate binding and consume session in one locked transaction."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM interactive_approval_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                conn.rollback()
                raise PermissionError("Interactive approval session not registered")
            record = self._row_to_record(row)
            if record.consumed_at is not None:
                conn.rollback()
                raise PermissionError("Interactive approval session already consumed")
            if record.is_expired:
                conn.rollback()
                raise PermissionError("Interactive approval session has expired")
            if record.request_id != expected_request_id:
                conn.rollback()
                raise PermissionError("Interactive session request_id mismatch")
            if record.operation_fingerprint != expected_fingerprint:
                conn.rollback()
                raise PermissionError("Interactive session fingerprint mismatch")
            if (
                record.tenant_id != expected_tenant
                or record.environment_id != expected_environment
                or record.company_id != expected_company
            ):
                conn.rollback()
                raise PermissionError("Interactive session target identity mismatch")
            if record.approved_intent != expected_approved:
                conn.rollback()
                raise PermissionError("Interactive session approved-intent mismatch")

            consumed_at = _now().isoformat()
            cur = conn.execute(
                """
                UPDATE interactive_approval_sessions
                SET consumed_at = ?
                WHERE session_id = ? AND consumed_at IS NULL
                """,
                (consumed_at, session_id),
            )
            if cur.rowcount != 1:
                conn.rollback()
                raise PermissionError("Interactive session could not be consumed atomically")
            conn.commit()
            return InteractiveSessionRecord(
                session_id=record.session_id,
                request_id=record.request_id,
                nonce=record.nonce,
                operation_fingerprint=record.operation_fingerprint,
                tenant_id=record.tenant_id,
                environment_id=record.environment_id,
                company_id=record.company_id,
                approved_intent=record.approved_intent,
                expires_at=record.expires_at,
                consumed_at=datetime.fromisoformat(consumed_at),
                created_at=record.created_at,
            )

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> InteractiveSessionRecord:
        consumed = row["consumed_at"]
        return InteractiveSessionRecord(
            session_id=row["session_id"],
            request_id=row["request_id"],
            nonce=row["nonce"],
            operation_fingerprint=row["operation_fingerprint"],
            tenant_id=row["tenant_id"],
            environment_id=row["environment_id"],
            company_id=row["company_id"],
            approved_intent=bool(row["approved_intent"]),
            expires_at=datetime.fromisoformat(row["expires_at"]),
            consumed_at=datetime.fromisoformat(consumed) if consumed else None,
            created_at=datetime.fromisoformat(row["created_at"]),
        )
