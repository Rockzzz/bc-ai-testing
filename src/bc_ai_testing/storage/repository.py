"""CRUD helpers for plans, approvals, and runs."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from bc_ai_testing.models.approval import ApprovalRequest
from bc_ai_testing.models.execution import TestRun
from bc_ai_testing.models.plan import TestPlan
from bc_ai_testing.storage.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TestRepository:
    __test__ = False  # Prevent pytest from collecting this as a test class

    def __init__(self, database: Database) -> None:
        self._db = database

    def save_plan(self, plan: TestPlan) -> None:
        plan.updated_at = datetime.now(timezone.utc)
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO test_plans (
                    id, title, objective, natural_language_request,
                    status, payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    objective=excluded.objective,
                    natural_language_request=excluded.natural_language_request,
                    status=excluded.status,
                    payload_json=excluded.payload_json,
                    updated_at=excluded.updated_at
                """,
                (
                    plan.id,
                    plan.title,
                    plan.objective,
                    plan.natural_language_request,
                    plan.status.value,
                    plan.model_dump_json(),
                    plan.created_at.isoformat(),
                    plan.updated_at.isoformat(),
                ),
            )
            conn.commit()

    def get_plan(self, plan_id: str) -> TestPlan | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM test_plans WHERE id = ?",
                (plan_id,),
            ).fetchone()
        if row is None:
            return None
        return TestPlan.model_validate_json(row["payload_json"])

    def list_plans(self, limit: int = 50) -> list[TestPlan]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM test_plans ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [TestPlan.model_validate_json(r["payload_json"]) for r in rows]

    def save_approval(self, request: ApprovalRequest) -> None:
        with self._db.connect() as conn:
            self._save_approval_conn(conn, request)
            conn.commit()

    def _save_approval_conn(self, conn, request: ApprovalRequest) -> None:
        conn.execute(
            """
            INSERT INTO approval_requests (
                id, plan_id, step_id, operation, summary,
                status, payload_json, created_at, decided_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                status=excluded.status,
                payload_json=excluded.payload_json,
                decided_at=excluded.decided_at
            """,
            (
                request.id,
                request.plan_id,
                request.step_id,
                request.operation.value,
                request.summary,
                request.status.value,
                request.model_dump_json(),
                request.created_at.isoformat(),
                request.decided_at.isoformat() if request.decided_at else None,
            ),
        )

    def get_approval(self, request_id: str) -> ApprovalRequest | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM approval_requests WHERE id = ?",
                (request_id,),
            ).fetchone()
        if row is None:
            return None
        return ApprovalRequest.model_validate_json(row["payload_json"])

    def transition_approval(
        self,
        request_id: str,
        *,
        from_status: str,
        updated: ApprovalRequest,
        expected_revision: int | None = None,
    ) -> ApprovalRequest | None:
        """Compare-and-swap approval status under BEGIN IMMEDIATE (multi-process safe).

        SQLite busy/locked errors raise PermissionError without mutating state —
        callers must leave uncertain writes IN_FLIGHT (never auto-release).
        """
        try:
            with self._db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT status, payload_json FROM approval_requests WHERE id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    conn.rollback()
                    return None
                if row["status"] != from_status:
                    conn.rollback()
                    return None
                current = ApprovalRequest.model_validate_json(row["payload_json"])
                if expected_revision is not None and current.revision != expected_revision:
                    conn.rollback()
                    return None
                if updated.id != request_id:
                    conn.rollback()
                    raise ValueError("transition_approval identity mismatch")
                # Status+revision already checked in this same transaction before write
                self._save_approval_conn(conn, updated)
                conn.commit()
                return updated
        except sqlite3.OperationalError as exc:
            raise PermissionError(
                f"Approval transition failed due to SQLite lock/busy ({exc}). "
                "State was not changed — uncertain writes remain IN_FLIGHT."
            ) from exc

    def list_pending_approvals(self, plan_id: str | None = None) -> list[ApprovalRequest]:
        sql = "SELECT payload_json FROM approval_requests WHERE status = 'pending'"
        params: list[str] = []
        if plan_id:
            sql += " AND plan_id = ?"
            params.append(plan_id)
        sql += " ORDER BY created_at ASC"
        with self._db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [ApprovalRequest.model_validate_json(r["payload_json"]) for r in rows]

    def list_approvals_for_plan(self, plan_id: str) -> list[ApprovalRequest]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """
                SELECT payload_json FROM approval_requests
                WHERE plan_id = ?
                ORDER BY created_at ASC
                """,
                (plan_id,),
            ).fetchall()
        return [ApprovalRequest.model_validate_json(r["payload_json"]) for r in rows]

    def save_run(self, run: TestRun) -> None:
        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO test_runs (
                    id, plan_id, title, status, payload_json,
                    started_at, finished_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    payload_json=excluded.payload_json,
                    started_at=excluded.started_at,
                    finished_at=excluded.finished_at
                """,
                (
                    run.id,
                    run.plan_id,
                    run.title,
                    run.status.value,
                    run.model_dump_json(),
                    run.started_at.isoformat() if run.started_at else None,
                    run.finished_at.isoformat() if run.finished_at else None,
                    run.created_at.isoformat(),
                ),
            )
            conn.commit()

    def get_run(self, run_id: str) -> TestRun | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM test_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        return TestRun.model_validate_json(row["payload_json"])

    def list_runs(self, limit: int = 50) -> list[TestRun]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM test_runs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [TestRun.model_validate_json(r["payload_json"]) for r in rows]

    def save_report_path(self, run_id: str, fmt: str, path: str) -> None:
        import uuid

        with self._db.connect() as conn:
            conn.execute(
                """
                INSERT INTO reports (id, run_id, format, path, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), run_id, fmt, path, _now()),
            )
            conn.commit()
