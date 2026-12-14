"""Independent environment and company identity checks.

Display names are never the security boundary. Sandbox status requires:
1. Explicit sandbox environment ID allowlist, and
2. Live Microsoft Admin Center type classification (when configured).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from bc_ai_testing.config.settings import Settings

if TYPE_CHECKING:
    from bc_ai_testing.core.environment_type import EnvironmentTypeVerifier


class EnvironmentKind(StrEnum):
    SANDBOX = "sandbox"
    PRODUCTION = "production"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class TargetIdentity:
    tenant_id: str
    environment_id: str
    company_id: str
    environment_display_name: str = ""
    company_name: str = ""


class EnvironmentGuard:
    """Fail-closed target validation for writes."""

    PRODUCTION_DISPLAY_NAMES = frozenset({"production", "prod"})

    def __init__(
        self,
        settings: Settings,
        type_verifier: EnvironmentTypeVerifier | None = None,
    ) -> None:
        self._settings = settings
        self._type_verifier = type_verifier

    def classify_environment(self, environment_id: str, display_name: str = "") -> EnvironmentKind:
        env_id = (environment_id or "").strip()
        display = (display_name or "").strip().lower()

        if not env_id:
            return EnvironmentKind.UNKNOWN

        # Explicit production markers — never treat as sandbox
        if env_id.lower() in self.PRODUCTION_DISPLAY_NAMES or display in self.PRODUCTION_DISPLAY_NAMES:
            return EnvironmentKind.PRODUCTION

        # Independent confirmation: ID must appear on the sandbox allowlist
        if env_id in self._settings.sandbox_environment_ids:
            return EnvironmentKind.SANDBOX

        # Display name containing "sandbox" must NOT upgrade an unverified ID
        return EnvironmentKind.UNKNOWN

    def assert_identity_allowlisted(self, target: TargetIdentity) -> None:
        s = self._settings
        if not target.tenant_id or target.tenant_id not in s.allowed_tenant_ids:
            raise PermissionError(
                f"Tenant ID '{target.tenant_id or '(empty)'}' is not allowlisted for writes"
            )
        if not target.environment_id or target.environment_id not in s.allowed_environment_ids:
            raise PermissionError(
                f"Environment ID '{target.environment_id or '(empty)'}' is not allowlisted for writes"
            )
        if not target.company_id or target.company_id not in s.allowed_company_ids:
            raise PermissionError(
                f"Company ID '{target.company_id or '(empty)'}' is not allowlisted for writes"
            )

        # Configured runtime target must match the identity being checked
        if s.bc_tenant_id and target.tenant_id != s.bc_tenant_id:
            raise PermissionError("Write target tenant does not match configured BC_TENANT_ID")
        if s.bc_environment_id and target.environment_id != s.bc_environment_id:
            raise PermissionError(
                "Write target environment does not match configured BC_ENVIRONMENT_ID"
            )
        if s.bc_company_id and target.company_id != s.bc_company_id:
            raise PermissionError("Write target company does not match configured BC_COMPANY_ID")

    def assert_sandbox(self, target: TargetIdentity) -> None:
        """Local allowlist checks (sync). Live Microsoft verification is separate."""
        kind = self.classify_environment(target.environment_id, target.environment_display_name)
        if kind == EnvironmentKind.PRODUCTION:
            raise PermissionError(
                f"Production environment rejected "
                f"(id={target.environment_id!r}, name={target.environment_display_name!r})"
            )
        if not self._settings.sandbox_environment_ids:
            raise PermissionError(
                "Writes blocked: BC_AI_TESTING_SANDBOX_ENVIRONMENT_IDS is empty — "
                "environment type cannot be independently verified"
            )
        if kind != EnvironmentKind.SANDBOX:
            raise PermissionError(
                f"Environment '{target.environment_id}' is not independently confirmed as sandbox. "
                f"A sandbox-like display name ({target.environment_display_name!r}) "
                "cannot override an invalid or unverified environment ID."
            )

    async def assert_live_sandbox_type(self, target: TargetIdentity) -> None:
        """Ask Microsoft Admin Center whether this environment is Sandbox."""
        if not self._settings.require_live_environment_type:
            return
        if self._type_verifier is None:
            raise PermissionError(
                "Writes blocked: live environment-type verifier is not configured. "
                "Microsoft classification is required before writes."
            )
        # Admin API path uses environment ID (security boundary — not display name)
        environment_id = (target.environment_id or "").strip()
        if not environment_id:
            raise PermissionError(
                "Writes blocked: environment ID is required for live type verification"
            )
        result = await self._type_verifier.verify(environment_id)
        if result.environment_name != environment_id:
            raise PermissionError(
                "Writes blocked: Admin Center environment ID mismatch "
                f"(requested {environment_id!r}, returned {result.environment_name!r})"
            )
        if result.kind == EnvironmentKind.PRODUCTION:
            raise PermissionError(
                f"Production environment rejected by Microsoft Admin Center "
                f"(id={result.environment_name!r}, type={result.type_name!r})"
            )
        if result.kind != EnvironmentKind.SANDBOX:
            raise PermissionError(
                f"Microsoft did not classify environment ID {environment_id!r} as Sandbox "
                f"(type={result.type_name!r}). Writes blocked."
            )
        if result.type_name != "Sandbox":
            raise PermissionError(
                f"Environment type must be exactly 'Sandbox' (got {result.type_name!r}). "
                "Writes blocked."
            )

    def assert_api_host_allowed(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme and parsed.scheme not in {"http", "https"}:
            raise PermissionError(f"Unsupported URL scheme for BC API: {parsed.scheme}")
        host = (parsed.hostname or "").lower()
        allowed = {h.lower() for h in self._settings.allowed_api_hosts}
        if not host or host not in allowed:
            raise PermissionError(
                f"API host '{host or '(empty)'}' is not on the allowed host list"
            )

    def assert_al_endpoint_allowed(self, endpoint: str) -> None:
        parsed = urlparse(endpoint)
        host = (parsed.hostname or "").lower()
        allowed = {h.lower() for h in self._settings.allowed_al_endpoint_hosts}
        if not allowed:
            raise PermissionError(
                "AL Test bridge endpoint rejected: no allowed_al_endpoint_hosts configured"
            )
        if not host or host not in allowed:
            raise PermissionError(f"AL Test bridge host '{host or '(empty)'}' is not allowlisted")

    def company_from_web_client_url(self, page_url: str) -> str | None:
        """Read company identity from the BC URL ?company= parameter (not page title)."""
        from urllib.parse import parse_qs

        try:
            params = parse_qs(urlparse(page_url).query)
            values = params.get("company") or []
            return values[0] if values else None
        except Exception:  # noqa: BLE001
            return None

    def assert_playwright_company(self, page_url: str) -> None:
        opened = self.company_from_web_client_url(page_url)
        if not opened:
            raise PermissionError(
                "Playwright write blocked: page URL has no company parameter "
                "(page title is not accepted as company proof)"
            )
        expected_name = self._settings.bc_company_name or ""
        expected_id = self._settings.bc_company_id
        if not expected_name and not expected_id:
            raise PermissionError(
                "Playwright write blocked: configure BC_COMPANY_NAME or BC_COMPANY_ID "
                "to validate the URL company parameter"
            )
        if expected_name and opened == expected_name:
            return
        if expected_id and opened == expected_id:
            return
        raise PermissionError(
            f"Playwright company mismatch: URL company={opened!r} "
            f"does not match BC_COMPANY_NAME/BC_COMPANY_ID"
        )
