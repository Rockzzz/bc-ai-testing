"""Application settings via environment and YAML."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _split_csv(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    return [part.strip() for part in str(value).split(",") if part.strip()]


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
    approval_ttl_seconds: int = Field(default=3600, ge=60)

    # BC connection — IDs are the security boundary; display names are not.
    bc_base_url: str = Field(
        default="https://api.businesscentral.dynamics.com",
        validation_alias="BC_BASE_URL",
    )
    bc_tenant_id: str = Field(default="", validation_alias="BC_TENANT_ID")
    bc_environment_id: str = Field(default="", validation_alias="BC_ENVIRONMENT_ID")
    bc_environment: str = Field(
        default="",
        validation_alias="BC_ENVIRONMENT",
        description="Display name only; never used as the write-security boundary.",
    )
    bc_company_id: str = Field(default="", validation_alias="BC_COMPANY_ID")
    bc_company_name: str = Field(
        default="",
        validation_alias="BC_COMPANY_NAME",
        description="Optional Web Client company Name for URL ?company= mapping.",
    )
    bc_api_version: str = Field(default="v2.0", validation_alias="BC_API_VERSION")
    bc_client_id: str = Field(default="", validation_alias="BC_CLIENT_ID")
    bc_credential_service: str = Field(
        default="bc-ai-testing",
        validation_alias="BC_CREDENTIAL_SERVICE",
    )
    bc_web_client_url: str = Field(default="", validation_alias="BC_WEB_CLIENT_URL")
    bc_playwright_headless: bool = Field(default=True, validation_alias="BC_PLAYWRIGHT_HEADLESS")

    # Explicit allowlists (fail closed when empty for writes)
    allowed_tenant_ids: list[str] = Field(default_factory=list)
    allowed_environment_ids: list[str] = Field(default_factory=list)
    allowed_company_ids: list[str] = Field(default_factory=list)
    # Environment IDs independently confirmed as sandbox (not display names)
    sandbox_environment_ids: list[str] = Field(default_factory=list)
    allowed_api_hosts: list[str] = Field(
        default_factory=lambda: ["api.businesscentral.dynamics.com"]
    )
    allowed_al_endpoint_hosts: list[str] = Field(default_factory=list)

    # Financial and inventory posting. Keep false unless a human enables a posting run.
    # This switch does not allow Release.
    test_allow_posting: bool = Field(default=False, validation_alias="TEST_ALLOW_POSTING")
    # Hard-to-reverse status changes such as Release. Keep false.
    # This switch does not allow posting, and TEST_ALLOW_POSTING does not allow Release.
    test_allow_irreversible: bool = Field(
        default=False, validation_alias="TEST_ALLOW_IRREVERSIBLE"
    )
    # Record deletion. Keep false. Does not allow posting or Release.
    test_allow_destructive: bool = Field(
        default=False, validation_alias="TEST_ALLOW_DESTRUCTIVE"
    )
    # Optional engines stay off. Enabling one does not start the others.
    enable_al_runner: bool = Field(default=False, validation_alias="ENABLE_AL_RUNNER")
    enable_test_toolkit: bool = Field(default=False, validation_alias="ENABLE_TEST_TOOLKIT")
    enable_al_mcp: bool = Field(default=False, validation_alias="ENABLE_AL_MCP")
    enable_evaluation: bool = Field(default=False, validation_alias="ENABLE_EVALUATION")
    enable_performance_toolkit: bool = Field(
        default=False, validation_alias="ENABLE_PERFORMANCE_TOOLKIT"
    )
    enable_computer_use: bool = Field(default=False, validation_alias="ENABLE_COMPUTER_USE")
    # Freefall MCP (adapters/freefall). Read-only: observe, decide, evidence.
    # Desktop writes are not implemented and there is no switch for them.
    freefall_mcp_command: str = Field(default="", validation_alias="FREEFALL_MCP_COMMAND")
    freefall_mcp_args: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["mcp"], validation_alias="FREEFALL_MCP_ARGS"
    )
    # Extra environment variable names passed to the Freefall process. Nothing else
    # is inherited. Cloud model keys are refused unless model egress is "cloud".
    freefall_env_passthrough: Annotated[list[str], NoDecode] = Field(
        default_factory=list, validation_alias="FREEFALL_ENV_PASSTHROUGH"
    )
    # Where screenshots may go for model questions (freefall_decide):
    #   none  - no model questions at all; observe and evidence only (default)
    #   local - the operator states Freefall's decider is a local model
    #   cloud - a cloud provider is approved (needs separate approval)
    computer_use_model_egress: Literal["none", "local", "cloud"] = Field(
        default="none", validation_alias="COMPUTER_USE_MODEL_EGRESS"
    )
    computer_use_pass_at: float = Field(
        default=0.85, ge=0.5, le=1.0, validation_alias="COMPUTER_USE_PASS_AT"
    )
    computer_use_fail_at: float = Field(
        default=0.15, ge=0.0, le=0.5, validation_alias="COMPUTER_USE_FAIL_AT"
    )
    # Local vision extraction for cu_read_value (adapters/freefall/vision.py). Separate
    # from Freefall's model egress: frames go only to a verified local Ollama on
    # loopback, and the framework, not the model, compares values.
    computer_use_vision_endpoint: str = Field(
        default="", validation_alias="COMPUTER_USE_VISION_ENDPOINT"
    )
    computer_use_vision_model: str = Field(
        default="", validation_alias="COMPUTER_USE_VISION_MODEL"
    )
    computer_use_vision_timeout_s: float = Field(
        default=300.0, gt=0, le=1800, validation_alias="COMPUTER_USE_VISION_TIMEOUT_S"
    )
    computer_use_call_timeout_s: float = Field(
        default=30.0, gt=0, le=300, validation_alias="COMPUTER_USE_CALL_TIMEOUT_S"
    )
    # Persistent Chromium stays off. A timing baseline does not turn this on.
    enable_persistent_browser: bool = Field(
        default=False, validation_alias="ENABLE_PERSISTENT_BROWSER"
    )
    al_runner_bin: str = Field(default="", validation_alias="AL_RUNNER_BIN")

    # Live Microsoft environment-type verification (Admin Center API)
    bc_admin_api_version: str = Field(default="v2.28", validation_alias="BC_ADMIN_API_VERSION")
    require_live_environment_type: bool = Field(default=True)

    # Human approval — interactive proof required; bare --by cli-user is insufficient
    approval_gate_secret_name: str = "approval-gate-secret"
    trusted_approval_channels: list[str] = Field(
        default_factory=lambda: ["interactive-cli", "desktop-ui"]
    )
    # decided_by labels recorded after interactive proof (not a security boundary alone)
    trusted_approval_sources: list[str] = Field(
        default_factory=lambda: ["interactive-human", "desktop-ui", "pytest"]
    )
    # REMOVED (P0.4): allow_noninteractive_approval is no longer a Settings/env flag.
    # Tests inject ApprovalManager(enable_test_harness=True) explicitly — never via env,
    # CLI, MCP, or production Settings.

    @field_validator(
        "allowed_tenant_ids",
        "allowed_environment_ids",
        "allowed_company_ids",
        "sandbox_environment_ids",
        "allowed_api_hosts",
        "allowed_al_endpoint_hosts",
        "trusted_approval_sources",
        "trusted_approval_channels",
        "freefall_mcp_args",
        "freefall_env_passthrough",
        mode="before",
    )
    @classmethod
    def _parse_csv_lists(cls, value: Any) -> list[str]:
        return _split_csv(value)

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
