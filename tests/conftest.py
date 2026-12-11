"""Shared pytest fixtures."""

from __future__ import annotations

from pathlib import Path

import pytest

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.scenarios.registry import ScenarioRegistry
from bc_ai_testing.storage.database import Database
from bc_ai_testing.storage.repository import TestRepository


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
    )


@pytest.fixture
def orchestrator(settings: Settings) -> TestOrchestrator:
    registry = ScenarioRegistry(settings.scenarios_dir)
    registry.reload()
    db = Database(settings.database_path)
    repo = TestRepository(db)
    return TestOrchestrator(settings=settings, registry=registry, repository=repo)
