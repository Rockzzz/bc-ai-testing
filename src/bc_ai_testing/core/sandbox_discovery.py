"""Read-only Business Central sandbox discovery (P1 / P1.1).

Authenticates via Entra client credentials, verifies Admin Center Sandbox
identity, lists companies with GET-only transport, and validates allowlists.
Never creates or modifies BC records.

P1.1 hardening:
- Exact host + API path allowlists for Entra, Admin Center, and companies URLs
- Redirect rejection on all discovery HTTP calls
- Secret redaction including exception surfaces (no secret-bearing ``__cause__``)
- Company discovery bound to configured tenant + environment ID only
"""

from __future__ import annotations

from typing import Any

import httpx

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.config.validation import (
    assert_no_secrets_in_payload,
    redact_exception_chain,
    redact_secrets,
)
from bc_ai_testing.core.discovery_endpoints import (
    DEFAULT_BC_API_HOST,
    DiscoveryEndpointKind,
    assert_discovery_endpoint,
    build_companies_url,
)
from bc_ai_testing.core.entra_auth import EntraClientCredentialsAuth
from bc_ai_testing.core.environment_guard import EnvironmentGuard, EnvironmentKind, TargetIdentity
from bc_ai_testing.core.environment_type import (
    AdminCenterEnvironmentTypeVerifier,
    EnvironmentTypeResult,
    EnvironmentTypeVerifier,
)
from bc_ai_testing.core.readonly_transport import ReadOnlyHttpClient, ReadOnlyTransportPolicy
from bc_ai_testing.models.discovery import (
    CompanyDiscoveryItem,
    DiscoveryStatus,
    SandboxDiscoveryReport,
)
from bc_ai_testing.secrets.credential_store import CredentialStore


class SandboxDiscoveryService:
    """Produce a verified, read-only sandbox environment discovery report."""

    def __init__(
        self,
        settings: Settings | None = None,
        credentials: CredentialStore | None = None,
        auth: EntraClientCredentialsAuth | None = None,
        type_verifier: EnvironmentTypeVerifier | None = None,
        readonly_client: ReadOnlyHttpClient | None = None,
        *,
        token_http_client: httpx.AsyncClient | None = None,
        admin_http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._credentials = credentials or CredentialStore(self._settings)
        self._auth = auth or EntraClientCredentialsAuth(
            self._settings, self._credentials, http_client=token_http_client
        )
        self._type_verifier = type_verifier
        self._admin_http = admin_http_client
        hosts = list(self._settings.allowed_api_hosts) or [DEFAULT_BC_API_HOST]
        self._readonly = readonly_client or ReadOnlyHttpClient(
            allowed_hosts=hosts,
            timeout=30.0,
            path_validator=lambda url: assert_discovery_endpoint(
                url, DiscoveryEndpointKind.COMPANIES, self._settings
            ),
        )
        self._policy = ReadOnlyTransportPolicy()
        self._env_guard = EnvironmentGuard(self._settings)

    async def discover(self) -> SandboxDiscoveryReport:
        report = SandboxDiscoveryReport(
            test_allow_posting=bool(self._settings.test_allow_posting),
            test_allow_irreversible=bool(self._settings.test_allow_irreversible),
            test_allow_destructive=bool(self._settings.test_allow_destructive),
            read_only=True,
        )
        if self._settings.test_allow_posting:
            report.status = DiscoveryStatus.BLOCKED
            report.errors.append(
                "Discovery blocked: TEST_ALLOW_POSTING must remain false for read-only discovery"
            )
            return self._finalize(report)
        if self._settings.test_allow_irreversible:
            report.status = DiscoveryStatus.BLOCKED
            report.errors.append(
                "Discovery blocked: TEST_ALLOW_IRREVERSIBLE must remain false for read-only discovery"
            )
            return self._finalize(report)
        if self._settings.test_allow_destructive:
            report.status = DiscoveryStatus.BLOCKED
            report.errors.append(
                "Discovery blocked: TEST_ALLOW_DESTRUCTIVE must remain false for read-only discovery"
            )
            return self._finalize(report)

        try:
            await self._authenticate(report)
            await self._verify_sandbox(report)
            await self._discover_companies(report)
            self._validate_allowlists(report)
        except PermissionError as exc:
            report.status = DiscoveryStatus.BLOCKED
            report.errors.append(redact_exception_chain(exc))
            return self._finalize(report)
        except Exception as exc:  # noqa: BLE001
            report.status = DiscoveryStatus.FAILED
            report.errors.append(redact_exception_chain(exc))
            return self._finalize(report)

        if (
            report.environment.get("type") == "Sandbox"
            and report.authentication.get("status") == "authenticated"
            and report.allowlist_validation.get("ok")
            and not report.errors
        ):
            report.status = DiscoveryStatus.SUCCESS
        else:
            report.status = DiscoveryStatus.FAILED

        return self._finalize(report)

    async def _authenticate(self, report: SandboxDiscoveryReport) -> None:
        _token, info = await self._auth.acquire_token()
        report.authentication = info.to_report_dict()
        # Drop any accidental token material
        report.authentication["access_token"] = "[REDACTED]"
        report.authentication["client_secret"] = "[REDACTED]"
        report.authentication["status"] = "authenticated"
        report.authentication["transport"] = "entra_client_credentials_get_token_post_only"

    async def _verify_sandbox(self, report: SandboxDiscoveryReport) -> None:
        s = self._settings
        environment_id = (s.bc_environment_id or "").strip()
        if not environment_id:
            raise PermissionError("BC_ENVIRONMENT_ID is required for sandbox discovery")
        if not s.bc_tenant_id:
            raise PermissionError("BC_TENANT_ID is required for sandbox discovery")

        # Local allowlist / production markers before live call
        target = TargetIdentity(
            tenant_id=s.bc_tenant_id,
            environment_id=environment_id,
            company_id=s.bc_company_id or "",
            environment_display_name=s.bc_environment,
            company_name=s.bc_company_name,
        )
        if s.allowed_tenant_ids and s.bc_tenant_id not in s.allowed_tenant_ids:
            raise PermissionError("Configured tenant is not on the allowed tenant allowlist")
        if s.allowed_environment_ids and environment_id not in s.allowed_environment_ids:
            raise PermissionError(
                "Configured environment ID is not on the allowed environment allowlist"
            )
        self._env_guard.assert_sandbox(target)

        verifier = self._type_verifier or AdminCenterEnvironmentTypeVerifier(
            self._settings,
            self._credentials,
            http_client=self._admin_http,
            token_provider=self._token_provider,
            enforce_discovery_endpoint=True,
        )
        result: EnvironmentTypeResult = await verifier.verify(environment_id)
        if result.environment_name != environment_id:
            raise PermissionError(
                f"Environment ID mismatch: requested {environment_id!r}, "
                f"returned {result.environment_name!r}"
            )
        if result.type_name != "Sandbox" or result.kind != EnvironmentKind.SANDBOX:
            raise PermissionError(
                f"Production or non-Sandbox environment rejected "
                f"(id={result.environment_name!r}, type={result.type_name!r})"
            )
        if result.aad_tenant_id and result.aad_tenant_id.lower() != s.bc_tenant_id.lower():
            raise PermissionError("Admin Center aadTenantId does not match BC_TENANT_ID")

        report.environment = {
            "environment_id": result.environment_name,
            "type": result.type_name,
            "kind": result.kind.value,
            "aad_tenant_id": result.aad_tenant_id,
            "configured_tenant_id": s.bc_tenant_id,
            "verified_by": type(verifier).__name__,
            "endpoint_validated": True,
            "transport": "GET-only",
            "status": "sandbox_verified",
        }

    async def _token_provider(self) -> str:
        token, _info = await self._auth.acquire_token()
        return token

    async def _discover_companies(self, report: SandboxDiscoveryReport) -> None:
        s = self._settings
        token, _info = await self._auth.acquire_token()
        url = build_companies_url(s)
        assert_discovery_endpoint(url, DiscoveryEndpointKind.COMPANIES, s)

        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        # Must go through GET-only client (path_validator already bound in ctor)
        response = await self._readonly.get(url, headers=headers)
        if response.status_code >= 400:
            raise PermissionError(
                f"Company discovery failed (HTTP {response.status_code})"
            )
        try:
            payload = response.json()
        except Exception:  # noqa: BLE001
            raise PermissionError("Company discovery returned non-JSON") from None

        values = payload.get("value") if isinstance(payload, dict) else None
        if not isinstance(values, list):
            raise PermissionError("Company discovery response missing value array")

        allowed = {c.lower() for c in s.allowed_company_ids}
        items: list[CompanyDiscoveryItem] = []
        for raw in values:
            if not isinstance(raw, dict):
                continue
            company_id = str(raw.get("id") or "").strip()
            name = str(raw.get("name") or "").strip()
            display = str(raw.get("displayName") or name).strip()
            if not company_id:
                continue
            items.append(
                CompanyDiscoveryItem(
                    id=company_id,
                    name=name,
                    display_name=display,
                    allowlisted=(not allowed) or company_id.lower() in allowed,
                )
            )
        report.companies = items
        report.endpoint_validation = {
            "companies_url_bound_to_tenant": s.bc_tenant_id,
            "companies_url_bound_to_environment": s.bc_environment_id,
            "companies_path_validated": True,
            "transport": "GET-only",
            "redirects": "rejected",
        }

    def _validate_allowlists(self, report: SandboxDiscoveryReport) -> None:
        s = self._settings
        configured_company = (s.bc_company_id or "").strip()
        allowed_companies = {c.lower() for c in s.allowed_company_ids}
        discovered_ids = {c.id.lower() for c in report.companies}

        configured_allowlisted = (
            not allowed_companies
            or (configured_company and configured_company.lower() in allowed_companies)
        )
        configured_discovered = (
            not configured_company or configured_company.lower() in discovered_ids
        )

        details: dict[str, Any] = {
            "configured_company_id": configured_company or None,
            "configured_company_allowlisted": configured_allowlisted,
            "configured_company_discovered": configured_discovered,
            "discovered_count": len(report.companies),
            "allowlisted_discovered_count": sum(1 for c in report.companies if c.allowlisted),
            "configured_tenant_id": s.bc_tenant_id,
            "configured_environment_id": s.bc_environment_id,
        }

        if allowed_companies and configured_company and not configured_allowlisted:
            report.errors.append(
                "Configured BC_COMPANY_ID is not on BC_AI_TESTING_ALLOWED_COMPANY_IDS"
            )
        if configured_company and report.companies and not configured_discovered:
            report.errors.append(
                "Configured BC_COMPANY_ID was not returned by read-only company discovery"
            )
        if not allowed_companies:
            report.warnings.append(
                "Company allowlist is empty — discovery succeeded but writes remain fail-closed"
            )

        details["ok"] = configured_allowlisted and (
            configured_discovered if report.companies else True
        )
        report.allowlist_validation = details

    def _finalize(self, report: SandboxDiscoveryReport) -> SandboxDiscoveryReport:
        # Force redaction markers on auth block
        if report.authentication:
            report.authentication["access_token"] = "[REDACTED]"
            report.authentication["client_secret"] = "[REDACTED]"
        # Scrub any secret-shaped strings from errors/warnings
        report.errors = [redact_secrets(e) for e in report.errors]
        report.warnings = [redact_secrets(w) for w in report.warnings]
        payload = report.to_safe_dict()
        blob = str(payload).lower()
        if "eyj" in blob and "[redacted" not in blob:
            raise PermissionError("Discovery report leaked credential material")
        assert_no_secrets_in_payload(
            {
                k: v
                for k, v in payload.items()
                if k != "authentication"
            }
        )
        return report

    def assert_write_methods_blocked(self) -> None:
        """Explicit guard used by tests and CLI self-checks."""
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            self._policy.assert_method_allowed(method)
