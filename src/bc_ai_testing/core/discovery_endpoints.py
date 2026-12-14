"""Allowed hostname and API-path validation for read-only discovery (P1.1).

GET-only is necessary but not sufficient: discovery must also refuse unintended
hosts and paths so credentials are never sent to the wrong endpoint.
"""

from __future__ import annotations

import re
from enum import StrEnum
from urllib.parse import urlparse

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.config.validation import mask_tenant_url

DEFAULT_BC_API_HOST = "api.businesscentral.dynamics.com"
DEFAULT_ENTRA_HOST = "login.microsoftonline.com"


class DiscoveryEndpointKind(StrEnum):
    ENTRA_TOKEN = "entra_token"
    ADMIN_ENVIRONMENT = "admin_environment"
    COMPANIES = "companies"


# Path templates use exact configured IDs (not wildcards that would accept another tenant).
_COMPANIES_RE = re.compile(
    r"^/v2\.0/"
    r"(?P<tenant>[0-9a-fA-F-]{36})/"
    r"(?P<env>[^/]+)/"
    r"api/"
    r"(?P<api>v[0-9]+(?:\.[0-9]+)?)/"
    r"companies/?$"
)
_ADMIN_ENV_RE = re.compile(
    r"^/admin/"
    r"(?P<ver>v[0-9]+(?:\.[0-9]+)?)/"
    r"applications/BusinessCentral/environments/"
    r"(?P<env>[^/]+)/?$"
)
_ENTRA_TOKEN_RE = re.compile(
    r"^/(?P<tenant>[0-9a-fA-F-]{36})/oauth2/v2\.0/token/?$"
)


def assert_https_host(url: str, *, allowed_hosts: set[str]) -> tuple[str, str]:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise PermissionError(
            f"Discovery endpoint requires HTTPS (got {parsed.scheme or 'missing'}) "
            f"for {mask_tenant_url(url)}"
        )
    host = (parsed.hostname or "").lower()
    if not host or host not in {h.lower() for h in allowed_hosts}:
        raise PermissionError(
            f"Host '{host or '(empty)'}' is not allowlisted for discovery "
            f"({mask_tenant_url(url)})"
        )
    path = parsed.path or "/"
    return host, path


def build_companies_url(settings: Settings) -> str:
    tenant = (settings.bc_tenant_id or "").strip()
    env = (settings.bc_environment_id or "").strip()
    if not tenant or not env:
        raise PermissionError(
            "Cannot build companies URL: BC_TENANT_ID and BC_ENVIRONMENT_ID are required"
        )
    api = (settings.bc_api_version or "v2.0").strip().strip("/")
    base = (settings.bc_base_url or f"https://{DEFAULT_BC_API_HOST}").rstrip("/")
    return f"{base}/v2.0/{tenant}/{env}/api/{api}/companies"


def build_admin_environment_url(settings: Settings) -> str:
    env = (settings.bc_environment_id or "").strip()
    if not env:
        raise PermissionError("Cannot build Admin Center URL: BC_ENVIRONMENT_ID is required")
    version = (settings.bc_admin_api_version or "v2.28").strip().strip("/")
    base = (settings.bc_base_url or f"https://{DEFAULT_BC_API_HOST}").rstrip("/")
    return (
        f"{base}/admin/{version}/applications/BusinessCentral/environments/{env}"
    )


def build_entra_token_url(settings: Settings) -> str:
    tenant = (settings.bc_tenant_id or "").strip()
    if not tenant:
        raise PermissionError("Cannot build token URL: BC_TENANT_ID is required")
    return f"https://{DEFAULT_ENTRA_HOST}/{tenant}/oauth2/v2.0/token"


def assert_discovery_endpoint(
    url: str,
    kind: DiscoveryEndpointKind,
    settings: Settings,
) -> None:
    """Fail closed unless URL host+path match the exact configured tenant/environment."""
    if kind == DiscoveryEndpointKind.ENTRA_TOKEN:
        allowed = {DEFAULT_ENTRA_HOST}
        host, path = assert_https_host(url, allowed_hosts=allowed)
        match = _ENTRA_TOKEN_RE.match(path)
        if not match:
            raise PermissionError(
                f"Entra token URL path is not allowed: {mask_tenant_url(url)}"
            )
        if match.group("tenant").lower() != settings.bc_tenant_id.lower():
            raise PermissionError(
                "Entra token URL tenant segment does not match BC_TENANT_ID"
            )
        expected = build_entra_token_url(settings)
        if url.rstrip("/") != expected.rstrip("/"):
            raise PermissionError(
                "Entra token URL does not match the exact configured tenant endpoint"
            )
        return

    allowed = {h.lower() for h in (settings.allowed_api_hosts or [DEFAULT_BC_API_HOST])}
    if DEFAULT_BC_API_HOST not in allowed and "api.businesscentral.dynamics.com" not in allowed:
        # Still require at least one host; settings may customize
        pass
    host, path = assert_https_host(url, allowed_hosts=allowed)

    if kind == DiscoveryEndpointKind.COMPANIES:
        match = _COMPANIES_RE.match(path)
        if not match:
            raise PermissionError(
                f"Companies discovery path is not allowed: {mask_tenant_url(url)}"
            )
        if match.group("tenant").lower() != settings.bc_tenant_id.lower():
            raise PermissionError(
                "Companies URL tenant segment does not match BC_TENANT_ID"
            )
        if match.group("env") != settings.bc_environment_id:
            raise PermissionError(
                "Companies URL environment segment does not match BC_ENVIRONMENT_ID"
            )
        expected = build_companies_url(settings)
        if url.rstrip("/") != expected.rstrip("/"):
            raise PermissionError(
                "Companies URL does not match the exact configured tenant/environment endpoint"
            )
        return

    if kind == DiscoveryEndpointKind.ADMIN_ENVIRONMENT:
        match = _ADMIN_ENV_RE.match(path)
        if not match:
            raise PermissionError(
                f"Admin Center environment path is not allowed: {mask_tenant_url(url)}"
            )
        if match.group("env") != settings.bc_environment_id:
            raise PermissionError(
                "Admin Center URL environment segment does not match BC_ENVIRONMENT_ID"
            )
        expected = build_admin_environment_url(settings)
        if url.rstrip("/") != expected.rstrip("/"):
            raise PermissionError(
                "Admin Center URL does not match the exact configured environment endpoint"
            )
        return

    raise PermissionError(f"Unknown discovery endpoint kind: {kind}")
