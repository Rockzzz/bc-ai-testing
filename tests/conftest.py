"""Shared pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.models.approval import ApprovalDecision
from bc_ai_testing.scenarios.registry import ScenarioRegistry
from bc_ai_testing.storage.database import Database
from bc_ai_testing.storage.repository import TestRepository

# Isolated sandbox identity used only in tests — not real tenant data
TEST_TENANT = "11111111-1111-1111-1111-111111111111"
TEST_ENV_ID = "sandbox-env-test-001"
TEST_COMPANY_ID = "22222222-2222-2222-2222-222222222222"
TEST_GATE_SECRET = "unit-test-approval-gate-secret"


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._store.pop((service, username), None)


@pytest.fixture(autouse=True)
def _memory_keyring() -> None:
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    backend.set_password("bc-ai-testing", "approval-gate-secret", TEST_GATE_SECRET)


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture
def scenarios_dir(repo_root: Path) -> Path:
    return repo_root / "scenarios"


@pytest.fixture
def settings(tmp_path: Path, scenarios_dir: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        scenarios_dir=scenarios_dir,
        approval_mode="require",
        config_path=tmp_path / "missing.yaml",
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
        trusted_approval_sources=["interactive-human", "desktop-ui", "pytest"],
        approval_ttl_seconds=3600,
        bc_credential_service="bc-ai-testing",
    )


@pytest.fixture
def type_verifier() -> StaticEnvironmentTypeVerifier:
    return StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"})


@pytest.fixture
def orchestrator(settings: Settings, type_verifier: StaticEnvironmentTypeVerifier) -> TestOrchestrator:
    registry = ScenarioRegistry(settings.scenarios_dir)
    registry.reload()
    db = Database(settings.database_path)
    repo = TestRepository(db)
    return TestOrchestrator(
        settings=settings,
        registry=registry,
        repository=repo,
        type_verifier=type_verifier,
        enable_test_harness=True,
    )


def make_test_approval_decision(
    request_id: str,
    *,
    approved: bool = True,
    approvals=None,
) -> ApprovalDecision:
    """Build a session-bound test decision via ApprovalManager test harness only."""
    if approvals is None:
        raise TypeError(
            "make_test_approval_decision requires approvals="
            "ApprovalManager(enable_test_harness=True)"
        )
    return approvals.build_test_decision(request_id, approved=approved)
