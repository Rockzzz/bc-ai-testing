"""Application settings via environment and YAML."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for the BC AI Testing Framework."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="BC_AI_TESTING_",
        extra="ignore",
        populate_by_name=True,
    )

    data_dir: Path = Path("./data")
    scenarios_dir: Path = Path("./scenarios")
    config_path: Path = Path("./config/default.yaml")
    log_level: str = "INFO"
    approval_mode: Literal["require", "auto_readonly", "auto_all"] = "require"

    # BC connection (also readable without prefix via Field aliases)
    bc_base_url: str = Field(
        default="https://api.businesscentral.dynamics.com",
        validation_alias="BC_BASE_URL",
    )
    bc_tenant_id: str = Field(default="", validation_alias="BC_TENANT_ID")
    bc_environment: str = Field(default="Production", validation_alias="BC_ENVIRONMENT")
    bc_company_id: str = Field(default="", validation_alias="BC_COMPANY_ID")
    bc_api_version: str = Field(default="v2.0", validation_alias="BC_API_VERSION")
    bc_client_id: str = Field(default="", validation_alias="BC_CLIENT_ID")
    bc_credential_service: str = Field(
        default="bc-ai-testing",
        validation_alias="BC_CREDENTIAL_SERVICE",
    )
    bc_web_client_url: str = Field(default="", validation_alias="BC_WEB_CLIENT_URL")
    bc_playwright_headless: bool = Field(default=True, validation_alias="BC_PLAYWRIGHT_HEADLESS")

    @property
    def database_path(self) -> Path:
        return self.data_dir / "bc_ai_testing.db"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"


def load_yaml_config(path: Path | None = None) -> dict[str, Any]:
    """Load optional YAML config file; returns empty dict if missing."""
    cfg_path = path or get_settings().config_path
    if not cfg_path.exists():
        return {}
    with cfg_path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Config root must be a mapping: {cfg_path}")
    return data


@lru_cache
def get_settings() -> Settings:
    return Settings()
