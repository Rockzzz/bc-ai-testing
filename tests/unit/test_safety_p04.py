"""P0.4 independent security verification — adversarial + multiprocessing."""

from __future__ import annotations

import base64
import json
import multiprocessing as mp
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.approval_session import InteractiveSessionRegistry
from bc_ai_testing.core.environment_guard import EnvironmentKind
from bc_ai_testing.core.environment_type import AdminCenterEnvironmentTypeVerifier
from bc_ai_testing.core.outcome_oracle import (
    OperationOutcome,
    OutcomeVerification,
    StaticOutcomeOracle,
    UnavailableOutcomeOracle,
)
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate, WriteIntent
from bc_ai_testing.core.environment_guard import EnvironmentGuard
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.core.write_permit import (
    WritePermitBinding,
    consume_write_permit,
    issue_write_permit,
    mutating_permit,
    require_mutating_permit,
    require_write_permit,
)
from bc_ai_testing.models.approval import ApprovalStatus
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, OperationKind
from bc_ai_testing.storage.database import Database
from bc_ai_testing.storage.repository import TestRepository
from tests.conftest import (
    TEST_COMPANY_ID,
    TEST_ENV_ID,
    TEST_GATE_SECRET,
    TEST_TENANT,
    make_test_approval_decision,
)


def _settings(tmp_path, **overrides: Any) -> Settings:
    base = dict(
        data_dir=tmp_path / "data",
        bc_tenant_id=TEST_TENANT,
        bc_environment_id=TEST_ENV_ID,
        bc_environment="Sandbox Display Name",
        bc_company_id=TEST_COMPANY_ID,
        bc_company_name="TEST CO",
        allowed_tenant_ids=[TEST_TENANT],
        allowed_environment_ids=[TEST_ENV_ID],
        allowed_company_ids=[TEST_COMPANY_ID],
        sandbox_environment_ids=[TEST_ENV_ID],
        allowed_api_hosts=["api.businesscentral.dynamics.com"],
        allowed_al_endpoint_hosts=["al-bridge.test.local"],
        test_allow_posting=False,
        require_live_environment_type=True,
        trusted_approval_channels=["interactive-cli", "desktop-ui"],
        approval_ttl_seconds=3600,
        bc_credential_service="bc-ai-testing",
        bc_client_id="test-client-id",
        bc_base_url="https://api.businesscentral.dynamics.com",
        bc_admin_api_version="v2.28",
    )
    base.update(overrides)
    return Settings(**base)


def _repo(tmp_path) -> TestRepository:
    return TestRepository(Database(tmp_path / "p04.db"))


def _gate(settings: Settings, repo: TestRepository) -> tuple[SafetyGate, ApprovalManager]:
    policy = PolicyEngine(settings)
    sessions = InteractiveSessionRegistry(settings.data_dir / "interactive_sessions.db")
    approvals = ApprovalManager(
        repo, policy, settings, session_registry=sessions, enable_test_harness=True
    )
    verifier = StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"})
    gate = SafetyGate(
        settings=settings,
        policy=policy,
        environment_guard=EnvironmentGuard(settings, type_verifier=verifier),
        approvals=approvals,
        type_verifier=verifier,
    )
    return gate, approvals


def _plan_step(params: dict | None = None) -> tuple[TestPlan, TestPlanStep]:
    step = TestPlanStep(
        id="s1",
        name="mut",
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        requires_approval=True,
        approved=False,
        params=params or {"path": "salesOrders", "body": {"customerNumber": "C1"}},
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    return plan, step


def _approve(approvals: ApprovalManager, plan: TestPlan) -> None:
    approvals._repo.save_plan(plan)  # noqa: SLF001
    pending = approvals.prepare_plan_approvals(plan)
    approvals.decide(make_test_approval_decision(pending[0].id, approvals=approvals))
    plan.steps[0].approved = True


def _url() -> str:
    return (
        f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
        f"{TEST_ENV_ID}/api/v2.0/companies({TEST_COMPANY_ID})/salesOrders"
    )


def _bc_jwt(aud: str = "https://api.businesscentral.dynamics.com") -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(
        json.dumps({"aud": aud, "tid": TEST_TENANT}).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.sig"


# ---------------------------------------------------------------------------
# 1. Admin Center identity
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_admin_rejects_environment_id_mismatch_vs_configured(tmp_path) -> None:
    settings = _settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"name": "other-env", "type": "Sandbox", "aadTenantId": TEST_TENANT},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value=_bc_jwt()),
        )
        with pytest.raises(PermissionError, match="does not match configured BC_ENVIRONMENT_ID"):
            await verifier.verify("other-env")


@pytest.mark.asyncio
async def test_admin_rejects_redirect(tmp_path) -> None:
    settings = _settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example/x"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value=_bc_jwt()),
        )
        with pytest.raises(PermissionError, match="redirect"):
            await verifier.verify(TEST_ENV_ID)


@pytest.mark.asyncio
async def test_admin_rejects_missing_aad_tenant(tmp_path) -> None:
    settings = _settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"name": TEST_ENV_ID, "type": "Sandbox"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value=_bc_jwt()),
        )
        with pytest.raises(PermissionError, match="aadTenantId"):
            await verifier.verify(TEST_ENV_ID)


@pytest.mark.asyncio
async def test_admin_rejects_wrong_jwt_audience(tmp_path) -> None:
    settings = _settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"name": TEST_ENV_ID, "type": "Sandbox", "aadTenantId": TEST_TENANT},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value=_bc_jwt(aud="https://graph.microsoft.com")),
        )
        with pytest.raises(PermissionError, match="audience"):
            await verifier.verify(TEST_ENV_ID)


@pytest.mark.asyncio
async def test_admin_accepts_sandbox_with_matching_ids(tmp_path) -> None:
    settings = _settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"name": TEST_ENV_ID, "type": "Sandbox", "aadTenantId": TEST_TENANT},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value=_bc_jwt()),
        )
        result = await verifier.verify(TEST_ENV_ID)
    assert result.kind == EnvironmentKind.SANDBOX
    assert result.type_name == "Sandbox"


# ---------------------------------------------------------------------------
# 2. Write permits — expiry, replay, payload mutation, cross-adapter
# ---------------------------------------------------------------------------


def test_permit_expiry_rejected() -> None:
    binding = issue_write_permit(
        token="tok-exp",
        operation_fingerprint="fp",
        adapter=AdapterType.BC_API.value,
        tenant_id=TEST_TENANT,
        environment_id=TEST_ENV_ID,
        company_id=TEST_COMPANY_ID,
        ttl_seconds=5,
    )
    expired = WritePermitBinding(
        token=binding.token,
        operation_fingerprint=binding.operation_fingerprint,
        adapter=binding.adapter,
        tenant_id=binding.tenant_id,
        environment_id=binding.environment_id,
        company_id=binding.company_id,
        issued_at=binding.issued_at - timedelta(minutes=10),
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    with pytest.raises(PermissionError, match="expired"):
        with mutating_permit(expired):
            pass


def test_permit_replay_after_session_rejected() -> None:
    binding = issue_write_permit(
        token="tok-replay",
        operation_fingerprint="fp",
        adapter=AdapterType.BC_API.value,
        tenant_id=TEST_TENANT,
        environment_id=TEST_ENV_ID,
        company_id=TEST_COMPANY_ID,
    )
    with mutating_permit(binding):
        require_mutating_permit(
            "POST",
            adapter=AdapterType.BC_API.value,
            operation_fingerprint="fp",
            tenant_id=TEST_TENANT,
            environment_id=TEST_ENV_ID,
            company_id=TEST_COMPANY_ID,
        )
    # After context exit the permit is consumed
    with pytest.raises(PermissionError, match="consumed|expired"):
        with mutating_permit(binding):
            pass


def test_cross_adapter_permit_reuse_rejected() -> None:
    binding = issue_write_permit(
        token="tok-x",
        operation_fingerprint="fp",
        adapter=AdapterType.BC_API.value,
        tenant_id=TEST_TENANT,
        environment_id=TEST_ENV_ID,
        company_id=TEST_COMPANY_ID,
    )
    with mutating_permit(binding):
        with pytest.raises(PermissionError, match="adapter mismatch"):
            require_write_permit(
                adapter=AdapterType.PLAYWRIGHT.value,
                operation_fingerprint="fp",
                tenant_id=TEST_TENANT,
                environment_id=TEST_ENV_ID,
                company_id=TEST_COMPANY_ID,
            )


@pytest.mark.asyncio
async def test_payload_mutation_after_approval_invalidates_write(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    # Mutate payload after approval — fingerprint must change
    step.params = {"path": "salesOrders", "body": {"customerNumber": "MUTATED"}}
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(PermissionError, match="fingerprint"):
        async with gate.write_session(intent):
            pass
    stored = approvals.find_step_approval(plan, step)
    assert stored is not None
    # Rejected before begin_write — approval must remain APPROVED (not silently released)
    assert stored.status == ApprovalStatus.APPROVED


def test_concurrent_permit_consume_only_once() -> None:
    binding = issue_write_permit(
        token="tok-once",
        operation_fingerprint="fp",
        adapter=AdapterType.BC_API.value,
        tenant_id=TEST_TENANT,
        environment_id=TEST_ENV_ID,
        company_id=TEST_COMPANY_ID,
    )
    results: list[str] = []

    def _consume() -> None:
        try:
            consume_write_permit(binding)
            results.append("ok")
        except PermissionError:
            results.append("err")

    import threading

    t1 = threading.Thread(target=_consume)
    t2 = threading.Thread(target=_consume)
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    assert results.count("ok") == 1
    assert results.count("err") == 1


# ---------------------------------------------------------------------------
# 3. Multiprocessing CAS
# ---------------------------------------------------------------------------


def _mp_begin_worker(db_path: str, data_dir: str, request_id: str, plan_json: str, step_id: str) -> str:
    """Child process: try begin_write on shared SQLite DB."""
    import keyring
    from keyring.backend import KeyringBackend

    class Mem(KeyringBackend):
        priority = 1
        _store: dict = {}

        def get_password(self, service, username):
            return self._store.get((service, username))

        def set_password(self, service, username, password):
            self._store[(service, username)] = password

        def delete_password(self, service, username):
            self._store.pop((service, username), None)

    keyring.set_keyring(Mem())
    keyring.set_password("bc-ai-testing", "approval-gate-secret", TEST_GATE_SECRET)

    settings = Settings(
        data_dir=Path(data_dir) / f"worker-{os.getpid()}",
        bc_tenant_id=TEST_TENANT,
        bc_environment_id=TEST_ENV_ID,
        bc_company_id=TEST_COMPANY_ID,
        allowed_tenant_ids=[TEST_TENANT],
        allowed_environment_ids=[TEST_ENV_ID],
        allowed_company_ids=[TEST_COMPANY_ID],
        sandbox_environment_ids=[TEST_ENV_ID],
        test_allow_posting=False,
        require_live_environment_type=False,
        bc_credential_service="bc-ai-testing",
    )
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    # Per-process session DB — only the approvals DB is shared for CAS under test
    sessions = InteractiveSessionRegistry(settings.data_dir / "sessions.db")
    repo = TestRepository(Database(Path(db_path)))
    approvals = ApprovalManager(
        repo, PolicyEngine(settings), settings, session_registry=sessions
    )
    plan = TestPlan.model_validate_json(plan_json)
    step = next(s for s in plan.steps if s.id == step_id)
    step.approved = True
    try:
        approvals.begin_write(plan, step)
        return "ok"
    except PermissionError:
        return "err"


def test_multiprocessing_cannot_double_begin_write(tmp_path) -> None:
    settings = _settings(tmp_path, require_live_environment_type=False)
    db_path = tmp_path / "mp.db"
    repo = TestRepository(Database(db_path))
    sessions = InteractiveSessionRegistry(tmp_path / "data" / "sessions.db")
    approvals = ApprovalManager(
        repo,
        PolicyEngine(settings),
        settings,
        session_registry=sessions,
        enable_test_harness=True,
    )
    plan, step = _plan_step()
    _approve(approvals, plan)
    plan_json = plan.model_dump_json()

    ctx = mp.get_context("spawn")
    with ctx.Pool(2) as pool:
        results = pool.starmap(
            _mp_begin_worker,
            [
                (str(db_path), str(tmp_path / "data"), "", plan_json, step.id),
                (str(db_path), str(tmp_path / "data"), "", plan_json, step.id),
            ],
        )
    assert results.count("ok") == 1
    assert results.count("err") == 1
    stored = repo.list_approvals_for_plan(plan.id)[-1]
    assert stored.status == ApprovalStatus.IN_FLIGHT


# ---------------------------------------------------------------------------
# 4. Test harness isolation + fresh-process startup
# ---------------------------------------------------------------------------


def test_fresh_process_startup_without_bypass_env() -> None:
    code = (
        "from bc_ai_testing.config.settings import Settings\n"
        "from bc_ai_testing.core.approval_manager import ApprovalManager\n"
        "from bc_ai_testing.core.policy_engine import PolicyEngine\n"
        "from bc_ai_testing.storage.database import Database\n"
        "from bc_ai_testing.storage.repository import TestRepository\n"
        "import tempfile, os\n"
        "from pathlib import Path\n"
        "os.environ.pop('BC_AI_TESTING_ALLOW_TEST_APPROVAL_BYPASS', None)\n"
        "os.environ.pop('BC_AI_TESTING_ALLOW_NONINTERACTIVE_APPROVAL', None)\n"
        "td = tempfile.mkdtemp()\n"
        "s = Settings(data_dir=Path(td)/'d', test_allow_posting=False)\n"
        "assert s.test_allow_posting is False\n"
        "r = TestRepository(Database(Path(td)/'x.db'))\n"
        "a = ApprovalManager(r, PolicyEngine(s), s)\n"
        "assert a._enable_test_harness is False\n"
        "print('OK_NO_BYPASS')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=str(Path(__file__).resolve().parents[2]),
        env={**os.environ, "PYTHONPATH": "src"},
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "OK_NO_BYPASS" in proc.stdout


def test_fresh_process_bypass_env_does_not_enable_harness() -> None:
    code = (
        "from bc_ai_testing.config.settings import Settings\n"
        "from bc_ai_testing.core.approval_manager import ApprovalManager\n"
        "from bc_ai_testing.core.policy_engine import PolicyEngine\n"
        "from bc_ai_testing.storage.database import Database\n"
        "from bc_ai_testing.storage.repository import TestRepository\n"
        "import tempfile, os\n"
        "from pathlib import Path\n"
        "os.environ['BC_AI_TESTING_ALLOW_TEST_APPROVAL_BYPASS']='1'\n"
        "os.environ['BC_AI_TESTING_ALLOW_NONINTERACTIVE_APPROVAL']='true'\n"
        "td = tempfile.mkdtemp()\n"
        "s = Settings(data_dir=Path(td)/'d', test_allow_posting=False)\n"
        "r = TestRepository(Database(Path(td)/'x.db'))\n"
        "a = ApprovalManager(r, PolicyEngine(s), s)\n"
        "assert a._enable_test_harness is False\n"
        "print('OK_BYPASS_IGNORED')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        cwd=str(Path(__file__).resolve().parents[2]),
        env={
            **os.environ,
            "PYTHONPATH": "src",
            "BC_AI_TESTING_ALLOW_TEST_APPROVAL_BYPASS": "1",
            "BC_AI_TESTING_ALLOW_NONINTERACTIVE_APPROVAL": "true",
        },
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "OK_BYPASS_IGNORED" in proc.stdout


# ---------------------------------------------------------------------------
# 5. Outcome recovery
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unknown_never_releases(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("timeout")
    req = approvals.find_step_approval(plan, step)
    approvals.set_outcome_oracle(UnavailableOutcomeOracle())
    still = await approvals.resolve_in_flight(req.id, plan=plan, step=step)
    assert still.status == ApprovalStatus.IN_FLIGHT


@pytest.mark.asyncio
async def test_confirmed_executed_cannot_retry(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("drop")
    req = approvals.find_step_approval(plan, step)
    approvals.set_outcome_oracle(
        StaticOutcomeOracle(
            OutcomeVerification(outcome=OperationOutcome.CONFIRMED_EXECUTED, evidence={}, message="ok")
        )
    )
    done = await approvals.resolve_in_flight(req.id, plan=plan, step=step)
    assert done.status == ApprovalStatus.CONSUMED
    with pytest.raises(PermissionError, match="consumed|in-flight"):
        await gate.assert_write_allowed(intent)


@pytest.mark.asyncio
async def test_unbound_oracle_evidence_keeps_in_flight(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    intent = WriteIntent(
        adapter=AdapterType.BC_API,
        operation=OperationKind.CREATE,
        params=step.params,
        plan=plan,
        step=step,
        request_url=_url(),
    )
    with pytest.raises(RuntimeError):
        async with gate.write_session(intent):
            raise RuntimeError("x")
    req = approvals.find_step_approval(plan, step)
    approvals.set_outcome_oracle(
        StaticOutcomeOracle(
            OutcomeVerification(
                outcome=OperationOutcome.CONFIRMED_EXECUTED,
                evidence={"operation_fingerprint": "wrong-fp"},
                message="spoof",
            ),
            bind_to_request=False,
        )
    )
    # Unbound evidence is demoted to UNKNOWN by the oracle — must not release
    still = await approvals.resolve_in_flight(req.id, plan=plan, step=step)
    assert still.status == ApprovalStatus.IN_FLIGHT
    stored = repo.get_approval(req.id)
    assert stored is not None
    assert stored.status == ApprovalStatus.IN_FLIGHT


def test_posting_disabled() -> None:
    assert Settings(test_allow_posting=False).test_allow_posting is False
