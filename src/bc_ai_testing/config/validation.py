"""Typed configuration inspection and actionable missing-config errors.

Patterns adapted from Testing-AL-go/playwright/utils/env.ts — never print secrets,
mask tenant GUIDs in diagnostics, fail early with exact missing names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

from bc_ai_testing.config.settings import Settings, get_settings

_GUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)

ConfigGroup = Literal["identity", "allowlist", "auth", "safety"]


@dataclass(frozen=True)
class ConfigVariable:
    name: str
    group: ConfigGroup
    required_for_writes: bool
    secret: bool
    printable: bool
    description: str


CONFIG_VARIABLES: list[ConfigVariable] = [
    ConfigVariable(
        "BC_TENANT_ID",
        "identity",
        True,
        False,
        False,
        "Entra tenant GUID used in BC API URLs",
    ),
    ConfigVariable(
        "BC_ENVIRONMENT_ID",
        "identity",
        True,
        False,
        True,
        "Environment ID (security boundary; not the display name alone)",
    ),
    ConfigVariable(
        "BC_COMPANY_ID",
        "identity",
        True,
        False,
        False,
        "Company GUID used in BC API company(...) segment",
    ),
    ConfigVariable(
        "BC_ENVIRONMENT",
        "identity",
        False,
        False,
        True,
        "Display name only — never the write-security boundary",
    ),
    ConfigVariable(
        "BC_COMPANY_NAME",
        "identity",
        False,
        False,
        False,
        "Optional Web Client company Name for ?company= URL checks",
    ),
    ConfigVariable(
        "BC_AI_TESTING_ALLOWED_TENANT_IDS",
        "allowlist",
        True,
        False,
        False,
        "Comma-separated tenant IDs permitted for writes",
    ),
    ConfigVariable(
        "BC_AI_TESTING_ALLOWED_ENVIRONMENT_IDS",
        "allowlist",
        True,
        False,
        True,
        "Comma-separated environment IDs permitted for writes",
    ),
    ConfigVariable(
        "BC_AI_TESTING_ALLOWED_COMPANY_IDS",
        "allowlist",
        True,
        False,
        False,
        "Comma-separated company IDs permitted for writes",
    ),
    ConfigVariable(
        "BC_AI_TESTING_SANDBOX_ENVIRONMENT_IDS",
        "allowlist",
        True,
        False,
        True,
        "Environment IDs independently confirmed as sandbox",
    ),
    ConfigVariable(
        "BC_CLIENT_ID",
        "auth",
        False,
        False,
        False,
        "OAuth app client id (secret lives in Credential Manager)",
    ),
    ConfigVariable(
        "TEST_ALLOW_POSTING",
        "safety",
        False,
        False,
        True,
        "Switch for financial and inventory posting (default false)",
    ),
    ConfigVariable(
        "TEST_ALLOW_IRREVERSIBLE",
        "safety",
        False,
        False,
        True,
        "Switch for hard-to-reverse status changes such as Release (default false)",
    ),
    ConfigVariable(
        "TEST_ALLOW_DESTRUCTIVE",
        "safety",
        False,
        False,
        True,
        "Switch for record deletion (default false). Does not allow posting or Release.",
    ),
]


@dataclass(frozen=True)
class ConfigStatus:
    name: str
    group: ConfigGroup
    required_for_writes: bool
    configured: bool
    display: str
    description: str


def _value_for(settings: Settings, name: str) -> str:
    mapping = {
        "BC_TENANT_ID": settings.bc_tenant_id,
        "BC_ENVIRONMENT_ID": settings.bc_environment_id,
        "BC_COMPANY_ID": settings.bc_company_id,
        "BC_ENVIRONMENT": settings.bc_environment,
        "BC_COMPANY_NAME": settings.bc_company_name,
        "BC_AI_TESTING_ALLOWED_TENANT_IDS": ",".join(settings.allowed_tenant_ids),
        "BC_AI_TESTING_ALLOWED_ENVIRONMENT_IDS": ",".join(settings.allowed_environment_ids),
        "BC_AI_TESTING_ALLOWED_COMPANY_IDS": ",".join(settings.allowed_company_ids),
        "BC_AI_TESTING_SANDBOX_ENVIRONMENT_IDS": ",".join(settings.sandbox_environment_ids),
        "BC_CLIENT_ID": settings.bc_client_id,
        "TEST_ALLOW_POSTING": "true" if settings.test_allow_posting else "false",
        "TEST_ALLOW_IRREVERSIBLE": "true" if settings.test_allow_irreversible else "false",
        "TEST_ALLOW_DESTRUCTIVE": "true" if settings.test_allow_destructive else "false",
    }
    return mapping.get(name, "")


def inspect_config(settings: Settings | None = None) -> list[ConfigStatus]:
    cfg = settings or get_settings()
    results: list[ConfigStatus] = []
    for variable in CONFIG_VARIABLES:
        value = _value_for(cfg, variable.name)
        closed_switches = {
            "TEST_ALLOW_POSTING",
            "TEST_ALLOW_IRREVERSIBLE",
            "TEST_ALLOW_DESTRUCTIVE",
        }
        configured = bool(value) and value != "false" if variable.name not in closed_switches else True
        if variable.name == "TEST_ALLOW_POSTING":
            configured = True
            display = "true" if cfg.test_allow_posting else "false"
        elif variable.name == "TEST_ALLOW_IRREVERSIBLE":
            configured = True
            display = "true" if cfg.test_allow_irreversible else "false"
        elif variable.name == "TEST_ALLOW_DESTRUCTIVE":
            configured = True
            display = "true" if cfg.test_allow_destructive else "false"
        elif not value:
            configured = False
            display = "not set"
        elif variable.secret or not variable.printable:
            configured = True
            display = "configured"
        else:
            configured = True
            display = value
        results.append(
            ConfigStatus(
                name=variable.name,
                group=variable.group,
                required_for_writes=variable.required_for_writes,
                configured=configured,
                display=display,
                description=variable.description,
            )
        )
    return results


def missing_write_config(settings: Settings | None = None) -> list[str]:
    cfg = settings or get_settings()
    missing: list[str] = []
    if not cfg.bc_tenant_id:
        missing.append("BC_TENANT_ID")
    if not cfg.bc_environment_id:
        missing.append("BC_ENVIRONMENT_ID")
    if not cfg.bc_company_id:
        missing.append("BC_COMPANY_ID")
    if not cfg.allowed_tenant_ids:
        missing.append("BC_AI_TESTING_ALLOWED_TENANT_IDS")
    if not cfg.allowed_environment_ids:
        missing.append("BC_AI_TESTING_ALLOWED_ENVIRONMENT_IDS")
    if not cfg.allowed_company_ids:
        missing.append("BC_AI_TESTING_ALLOWED_COMPANY_IDS")
    if not cfg.sandbox_environment_ids:
        missing.append("BC_AI_TESTING_SANDBOX_ENVIRONMENT_IDS")
    return missing


def format_missing_config_error(missing: list[str]) -> str:
    lines = [
        "Missing required Business Central safety configuration for writes:",
        "",
        *[f"  {name}" for name in missing],
        "",
        "Edit .env (never commit it) or set process environment variables.",
        "Allowlists must use IDs — environment display names are not a security boundary.",
        "Set secrets with: bc-ai-testing secrets set bc-client-secret",
    ]
    return "\n".join(lines)


def require_write_config(settings: Settings | None = None) -> None:
    missing = missing_write_config(settings)
    if missing:
        raise PermissionError(format_missing_config_error(missing))


def mask_tenant_url(url: str) -> str:
    """Mask tenant GUIDs for safe diagnostics (Testing-AL-go describeClientUrl pattern)."""
    try:
        parsed = urlparse(url)
        path = _GUID.sub("<tenant-guid>", parsed.path)
        return f"{parsed.scheme}://{parsed.netloc}{path}"
    except Exception:  # noqa: BLE001
        return "(unresolvable URL)"


_SECRET_PATTERNS = [
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9\-._~+/]+=*"),
    re.compile(r"(?i)(access_token[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+"),
    re.compile(r"(?i)(client_secret[\"']?\s*[:=]\s*[\"']?)[^\"'\s,&}]+"),
    re.compile(r"(?i)(client_secret=)[^&\s]+"),
    re.compile(r"(?i)(password[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+"),
    re.compile(r"(?i)(refresh_token[\"']?\s*[:=]\s*[\"']?)[^\"'\s,}]+"),
    re.compile(r"eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+"),  # JWT
]

def redact_secrets(text: str) -> str:
    """Remove credentials and tokens from log/report strings."""
    if not text:
        return text
    redacted = text
    for pattern in _SECRET_PATTERNS:
        if pattern.pattern.startswith("(?i)(bearer"):
            redacted = pattern.sub(r"\1[REDACTED]", redacted)
        elif "eyJ" in pattern.pattern:
            redacted = pattern.sub("[REDACTED_JWT]", redacted)
        else:
            redacted = pattern.sub(r"\1[REDACTED]", redacted)
    return redacted


def safe_permission_error(message: str) -> PermissionError:
    """Build a PermissionError with redacted text for report/log surfaces.

    Callers should raise with ``from None`` so httpx/transport ``__cause__``
    (which may embed form bodies containing ``client_secret``) is not attached.
    """
    return PermissionError(redact_secrets(message))


def redact_exception_chain(exc: BaseException) -> str:
    """Flatten exception + cause messages with secret redaction for reports/logs."""
    parts: list[str] = [redact_secrets(str(exc))]
    current: BaseException | None = exc.__cause__ or exc.__context__
    depth = 0
    while current is not None and depth < 5:
        parts.append(redact_secrets(str(current)))
        current = current.__cause__ or current.__context__
        depth += 1
    return " | ".join(parts)


def assert_no_secrets_in_payload(payload: object) -> None:
    """Fail closed if a report/log object still contains unredacted JWTs or secrets."""
    raw = str(payload)
    if re.search(r"eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+", raw):
        raise PermissionError(
            "Refusing to emit discovery output that may contain credentials"
        )
    # Form-urlencoded secret leak (e.g. exception dumps of token POST bodies)
    if re.search(r"(?i)client_secret=(?!\[REDACTED\])[^\s&\"']+", raw):
        raise PermissionError(
            "Refusing to emit discovery output that may contain credentials"
        )
