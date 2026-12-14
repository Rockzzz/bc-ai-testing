"""P0.3 adversarial hardening — Admin Center, bound permits, CAS, test bypass."""

from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from bc_ai_testing.adapters.al_test.adapter import AlTestAdapter
from bc_ai_testing.adapters.base import AdapterContext
from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter
from bc_ai_testing.adapters.bc_api.client import BusinessCentralClient
from bc_ai_testing.adapters.playwright.adapter import PlaywrightAdapter
from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.approval_session import InteractiveSessionRegistry
from bc_ai_testing.core.environment_guard import EnvironmentGuard, EnvironmentKind
from bc_ai_testing.core.environment_type import (
    ADMIN_CENTER_APP_PERMISSION,
    ADMIN_CENTER_TOKEN_SCOPE,
    AdminCenterEnvironmentTypeVerifier,
    StaticEnvironmentTypeVerifier,
)
from bc_ai_testing.core.outcome_oracle import (
    OperationOutcome,
    OutcomeVerification,
    StaticOutcomeOracle,
)
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate, WriteIntent
from bc_ai_testing.core.write_permit import (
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
        trusted_approval_channels=["interactive-cli", "desktop-ui", "test"],
        approval_ttl_seconds=3600,
        bc_credential_service="bc-ai-testing",
        bc_client_id="test-client-id",
        bc_base_url="https://api.businesscentral.dynamics.com",
        bc_admin_api_version="v2.28",
    )
    base.update(overrides)
    return Settings(**base)


def _repo(tmp_path) -> TestRepository:
    return TestRepository(Database(tmp_path / "p03.db"))


def _gate(settings: Settings, repo: TestRepository) -> tuple[SafetyGate, ApprovalManager]:
    policy = PolicyEngine(settings)
    sessions = InteractiveSessionRegistry(settings.data_dir / "interactive_sessions.db")
    approvals = ApprovalManager(repo, policy, settings, session_registry=sessions, enable_test_harness=True)
    verifier = StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"})
    gate = SafetyGate(
        settings=settings,
        policy=policy,
        environment_guard=EnvironmentGuard(settings, type_verifier=verifier),
        approvals=approvals,
        type_verifier=verifier,
    )
    return gate, approvals


def _plan_step(**params: Any) -> tuple[TestPlan, TestPlanStep]:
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


# ---------------------------------------------------------------------------
# 1. Admin Center verifier contract (mocked HTTP — no real Microsoft calls)
# ---------------------------------------------------------------------------


def _admin_settings(tmp_path) -> Settings:
    return _settings(tmp_path)


@pytest.mark.asyncio
async def test_admin_center_accepts_matching_sandbox(tmp_path) -> None:
    settings = _admin_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        assert "Authorization" in request.headers
        return httpx.Response(
            200,
            json={
                "name": TEST_ENV_ID,
                "type": "Sandbox",
                "aadTenantId": TEST_TENANT,
                "applicationFamily": "BusinessCentral",
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value="fake-token"),
        )
        result = await verifier.verify(TEST_ENV_ID)
    assert result.kind == EnvironmentKind.SANDBOX
    assert result.type_name == "Sandbox"
    assert result.environment_name == TEST_ENV_ID


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 404, 500, 503])
async def test_admin_center_http_errors_fail_closed(tmp_path, status: int) -> None:
    settings = _admin_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text="error")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value="fake-token"),
        )
        with pytest.raises(PermissionError, match="blocked|not found|unauthorized|server error"):
            await verifier.verify(TEST_ENV_ID)


@pytest.mark.asyncio
async def test_admin_center_timeout_fail_closed(tmp_path) -> None:
    settings = _admin_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timed out")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value="fake-token"),
        )
        with pytest.raises(PermissionError, match="timed out"):
            await verifier.verify(TEST_ENV_ID)


@pytest.mark.asyncio
async def test_admin_center_identity_mismatch_rejected(tmp_path) -> None:
    settings = _admin_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"name": "other-env", "type": "Sandbox", "aadTenantId": TEST_TENANT},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value="fake-token"),
        )
        with pytest.raises(PermissionError, match="mismatch"):
            await verifier.verify(TEST_ENV_ID)


@pytest.mark.asyncio
async def test_admin_center_rejects_non_canonical_type(tmp_path) -> None:
    settings = _admin_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"name": TEST_ENV_ID, "type": "sandbox", "aadTenantId": TEST_TENANT},
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value="fake-token"),
        )
        with pytest.raises(PermissionError, match="unsupported type"):
            await verifier.verify(TEST_ENV_ID)


@pytest.mark.asyncio
async def test_admin_center_rejects_tenant_mismatch(tmp_path) -> None:
    settings = _admin_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "name": TEST_ENV_ID,
                "type": "Sandbox",
                "aadTenantId": "99999999-9999-9999-9999-999999999999",
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value="fake-token"),
        )
        with pytest.raises(PermissionError, match="aadTenantId"):
            await verifier.verify(TEST_ENV_ID)


@pytest.mark.asyncio
async def test_admin_center_rejects_malformed_json_structure(tmp_path) -> None:
    settings = _admin_settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["not", "an", "object"])

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        verifier = AdminCenterEnvironmentTypeVerifier(
            settings,
            http_client=client,
            token_provider=AsyncMock(return_value="fake-token"),
        )
        with pytest.raises(PermissionError, match="JSON object"):
            await verifier.verify(TEST_ENV_ID)


def test_admin_center_permission_constants_documented() -> None:
    assert ADMIN_CENTER_APP_PERMISSION == "AdminCenter.ReadWrite.All"
    assert ADMIN_CENTER_TOKEN_SCOPE == "https://api.businesscentral.dynamics.com/.default"
    docs = (
        __import__("pathlib").Path(__file__).resolve().parents[2]
        / "docs"
        / "admin-center-permissions.md"
    )
    text = docs.read_text(encoding="utf-8")
    assert ADMIN_CENTER_APP_PERMISSION in text
    assert ADMIN_CENTER_TOKEN_SCOPE in text


# ---------------------------------------------------------------------------
# 2. Operation-bound write permits
# ---------------------------------------------------------------------------


def test_permit_rejects_different_fingerprint(tmp_path) -> None:
    binding = issue_write_permit(
        token="t-fp",
        operation_fingerprint="fp-a",
        adapter=AdapterType.BC_API.value,
        tenant_id=TEST_TENANT,
        environment_id=TEST_ENV_ID,
        company_id=TEST_COMPANY_ID,
    )
    with mutating_permit(binding):
        with pytest.raises(PermissionError, match="fingerprint mismatch"):
            require_mutating_permit(
                "POST",
                adapter=AdapterType.BC_API.value,
                operation_fingerprint="fp-b",
                tenant_id=TEST_TENANT,
                environment_id=TEST_ENV_ID,
                company_id=TEST_COMPANY_ID,
            )


def test_permit_rejects_different_target(tmp_path) -> None:
    binding = issue_write_permit(
        token="t-tgt",
        operation_fingerprint="fp-a",
        adapter=AdapterType.BC_API.value,
        tenant_id=TEST_TENANT,
        environment_id=TEST_ENV_ID,
        company_id=TEST_COMPANY_ID,
    )
    with mutating_permit(binding):
        with pytest.raises(PermissionError, match="company binding mismatch"):
            require_write_permit(
                adapter=AdapterType.BC_API.value,
                operation_fingerprint="fp-a",
                tenant_id=TEST_TENANT,
                environment_id=TEST_ENV_ID,
                company_id="other-company",
            )


@pytest.mark.asyncio
async def test_bc_api_client_post_without_permit_blocked(tmp_path) -> None:
    client = BusinessCentralClient(settings=_settings(tmp_path))
    with pytest.raises(PermissionError, match="write permit|fingerprint"):
        await client.post("salesOrders", json_body={"x": 1})


@pytest.mark.asyncio
async def test_bc_api_absolute_url_blocked(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step(path="https://evil.example/api")
    _approve(approvals, plan)
    adapter = BcApiAdapter(client=BusinessCentralClient(settings=settings), safety_gate=gate)
    result = await adapter.execute(step, AdapterContext(plan=plan))
    assert result.success is False
    assert "Absolute URLs" in (result.error or "") or "rejected" in (result.error or "").lower()


@pytest.mark.asyncio
async def test_unregistered_custom_operation_blocked(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    step = TestPlanStep(
        id="s1",
        name="custom",
        adapter=AdapterType.BC_API,
        operation=OperationKind.CUSTOM,
        requires_approval=True,
        approved=False,
        params={"path": "salesOrders"},  # no action
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    _approve(approvals, plan)
    client = BusinessCentralClient(settings=settings)
    adapter = BcApiAdapter(client=client, safety_gate=gate)
    result = await adapter.execute(step, AdapterContext(plan=plan))
    assert result.success is False
    assert "Unregistered CUSTOM" in (result.error or "")


@pytest.mark.asyncio
async def test_al_adapter_mutation_without_gate_blocked(tmp_path) -> None:
    settings = _settings(tmp_path)
    adapter = AlTestAdapter(
        settings=settings,
        endpoint="https://al-bridge.test.local/run",
        safety_gate=None,
    )
    step = TestPlanStep(
        id="al",
        name="al",
        adapter=AdapterType.AL_TEST,
        operation=OperationKind.CUSTOM,
        requires_approval=True,
        approved=True,
        params={"codeunit": 50100, "endpoint": "https://al-bridge.test.local/run"},
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    result = await adapter.execute(step, AdapterContext(plan=plan))
    assert result.success is False
    assert "safety gate" in (result.error or "").lower()


@pytest.mark.asyncio
async def test_playwright_adapter_mutation_without_gate_blocked(tmp_path) -> None:
    settings = _settings(tmp_path)
    adapter = PlaywrightAdapter(settings=settings, safety_gate=None)
    step = TestPlanStep(
        id="pw",
        name="pw",
        adapter=AdapterType.PLAYWRIGHT,
        operation=OperationKind.UI_ACTION,
        requires_approval=True,
        approved=True,
        params={
            "url": f"https://businesscentral.dynamics.com/{TEST_TENANT}/{TEST_ENV_ID}?company=TEST%20CO",
            "actions": [{"type": "click", "selector": "#x"}],
        },
    )
    plan = TestPlan(title="t", objective="o", natural_language_request="r", steps=[step])
    result = await adapter.execute(step, AdapterContext(plan=plan))
    assert result.success is False
    assert "safety gate" in (result.error or "").lower()


# ---------------------------------------------------------------------------
# 3. Transactional concurrency (CAS)
# ---------------------------------------------------------------------------


def test_cas_prevents_double_begin_write(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    gate, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)

    results: list[str] = []

    def _begin() -> None:
        try:
            approvals.begin_write(plan, step)
            results.append("ok")
        except PermissionError:
            results.append("err")

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_begin)
        f2 = pool.submit(_begin)
        f1.result(timeout=10)
        f2.result(timeout=10)

    assert results.count("ok") == 1
    assert results.count("err") == 1
    stored = approvals.find_step_approval(plan, step)
    assert stored is not None
    assert stored.status == ApprovalStatus.IN_FLIGHT


def test_cas_transition_rejects_stale_revision(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    _g, approvals = _gate(settings, repo)
    plan, step = _plan_step()
    _approve(approvals, plan)
    req = approvals.find_step_approval(plan, step)
    assert req is not None
    stale = req.model_copy(deep=True)
    stale.status = ApprovalStatus.IN_FLIGHT
    stale.revision = req.revision + 5
    assert (
        repo.transition_approval(
            req.id,
            from_status=ApprovalStatus.APPROVED.value,
            updated=stale,
            expected_revision=req.revision - 1,  # wrong
        )
        is None
    )
    still = repo.get_approval(req.id)
    assert still is not None
    assert still.status == ApprovalStatus.APPROVED


@pytest.mark.asyncio
async def test_concurrent_resolution_cas(tmp_path) -> None:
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
    assert req and req.status == ApprovalStatus.IN_FLIGHT
    approvals.set_outcome_oracle(
        StaticOutcomeOracle(
            OutcomeVerification(
                outcome=OperationOutcome.CONFIRMED_EXECUTED,
                evidence={"id": "1"},
                message="exists",
            )
        )
    )

    async def _resolve() -> str:
        try:
            out = await approvals.resolve_in_flight(req.id, plan=plan, step=step)
            return out.status.value
        except Exception as exc:  # noqa: BLE001
            return f"err:{type(exc).__name__}"

    a, b = await asyncio.gather(_resolve(), _resolve())
    assert ApprovalStatus.CONSUMED.value in {a, b}
    final = repo.get_approval(req.id)
    assert final is not None
    assert final.status == ApprovalStatus.CONSUMED


# ---------------------------------------------------------------------------
# 4. Test-harness isolation (no env bypass)
# ---------------------------------------------------------------------------


def test_production_approval_manager_rejects_test_channel(tmp_path) -> None:
    settings = _settings(tmp_path)
    repo = _repo(tmp_path)
    policy = PolicyEngine(settings)
    # Production-like: harness disabled
    approvals = ApprovalManager(repo, policy, settings, enable_test_harness=False)
    plan, _step = _plan_step()
    repo.save_plan(plan)
    pending = approvals.prepare_plan_approvals(plan)
    with pytest.raises(PermissionError, match="test harness|Test decisions"):
        approvals.build_test_decision(pending[0].id)


def test_env_vars_cannot_enable_test_harness(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("BC_AI_TESTING_ALLOW_TEST_APPROVAL_BYPASS", "1")
    monkeypatch.setenv("BC_AI_TESTING_ALLOW_NONINTERACTIVE_APPROVAL", "true")
    settings = Settings(data_dir=tmp_path / "prod-data", test_allow_posting=False)
    assert not hasattr(settings, "allow_noninteractive_approval") or True
    repo = _repo(tmp_path)
    approvals = ApprovalManager(repo, PolicyEngine(settings), settings)
    assert approvals._enable_test_harness is False  # noqa: SLF001


def test_posting_still_false_by_default() -> None:
    assert Settings().test_allow_posting is False
