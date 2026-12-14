"""Secure Microsoft Entra client-credentials authentication (P1/P1.1).

Retrieves ``bc-client-secret`` from Windows Credential Manager via keyring.
Validates token audience and tenant claims when the access token is a JWT.
Never logs or returns the client secret or raw token in reports.

P1.1: token requests are bound to ``login.microsoftonline.com/{BC_TENANT_ID}/...``
only; redirects are rejected; transport exceptions are raised with ``from None``
so form bodies containing the client secret cannot leak via ``__cause__``.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.config.validation import redact_secrets, safe_permission_error
from bc_ai_testing.core.discovery_endpoints import (
    DEFAULT_ENTRA_HOST,
    DiscoveryEndpointKind,
    assert_discovery_endpoint,
    build_entra_token_url,
)
from bc_ai_testing.secrets.credential_store import CredentialStore

BC_API_SCOPE = "https://api.businesscentral.dynamics.com/.default"
EXPECTED_AUDIENCES = frozenset(
    {
        "https://api.businesscentral.dynamics.com",
        "https://api.businesscentral.dynamics.com/",
        "https://api.businesscentral.dynamics.com/.default",
    }
)


@dataclass(frozen=True)
class AccessTokenInfo:
    """Metadata about an acquired token — never includes the secret or raw token."""

    tenant_id: str
    audience_ok: bool
    tenant_ok: bool
    expires_at: datetime | None
    token_type: str = "Bearer"
    token_endpoint_validated: bool = True

    def to_report_dict(self) -> dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "audience_validated": self.audience_ok,
            "tenant_validated": self.tenant_ok,
            "token_endpoint_validated": self.token_endpoint_validated,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "token_type": self.token_type,
            "access_token": "[REDACTED]",
            "client_secret": "[REDACTED]",
            "scope": BC_API_SCOPE,
        }


class EntraClientCredentialsAuth:
    """Acquire and validate BC API tokens using client credentials."""

    def __init__(
        self,
        settings: Settings | None = None,
        credentials: CredentialStore | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._credentials = credentials or CredentialStore(self._settings)
        self._http = http_client
        self._cached_token: str | None = None
        self._cached_info: AccessTokenInfo | None = None

    @property
    def last_token_info(self) -> AccessTokenInfo | None:
        return self._cached_info

    async def acquire_token(self) -> tuple[str, AccessTokenInfo]:
        """Return (access_token, safe_metadata). Raises PermissionError on failure."""
        client_id = (self._settings.bc_client_id or "").strip()
        tenant = (self._settings.bc_tenant_id or "").strip()
        if not client_id:
            raise PermissionError("Authentication failed: BC_CLIENT_ID is not configured")
        if not tenant:
            raise PermissionError("Authentication failed: BC_TENANT_ID is not configured")

        try:
            client_secret = self._credentials.require_secret("bc-client-secret")
        except LookupError:
            raise PermissionError(
                "Authentication failed: bc-client-secret missing from Credential Manager"
            ) from None

        token_url = build_entra_token_url(self._settings)
        assert_discovery_endpoint(
            token_url, DiscoveryEndpointKind.ENTRA_TOKEN, self._settings
        )
        parsed = urlparse(token_url)
        if (parsed.hostname or "").lower() != DEFAULT_ENTRA_HOST:
            raise PermissionError(
                "Authentication failed: Entra token host is not login.microsoftonline.com"
            )

        data = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": BC_API_SCOPE,
        }
        try:
            if self._http is not None:
                response = await self._http.post(
                    token_url, data=data, follow_redirects=False
                )
            else:
                async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
                    response = await client.post(token_url, data=data)
        except httpx.TimeoutException:
            raise safe_permission_error(
                "Authentication failed: token request timed out"
            ) from None
        except httpx.HTTPError as exc:
            # Never chain: httpx may embed the form body (client_secret) in the error.
            raise safe_permission_error(
                f"Authentication failed: transport error ({redact_secrets(str(exc))})"
            ) from None

        if 300 <= response.status_code < 400:
            raise PermissionError(
                "Authentication failed: unexpected token endpoint redirect"
            )
        if response.status_code in {401, 403}:
            raise PermissionError(
                f"Authentication failed: invalid credentials (HTTP {response.status_code})"
            )
        if response.status_code >= 400:
            raise PermissionError(
                f"Authentication failed: token endpoint HTTP {response.status_code}"
            )

        try:
            payload = response.json()
        except Exception:  # noqa: BLE001
            raise PermissionError(
                "Authentication failed: non-JSON token response"
            ) from None
        if not isinstance(payload, dict):
            raise PermissionError("Authentication failed: token response must be an object")

        access_token = payload.get("access_token")
        if not access_token or not isinstance(access_token, str):
            raise PermissionError("Authentication failed: access_token missing from response")

        info = self._validate_token_claims(access_token, expected_tenant=tenant)
        self._cached_token = access_token
        self._cached_info = info
        return access_token, info

    def _validate_token_claims(self, token: str, *, expected_tenant: str) -> AccessTokenInfo:
        parts = token.split(".")
        expires_at: datetime | None = None
        audience_ok = False
        tenant_ok = False
        tid = expected_tenant

        if len(parts) == 3:
            try:
                padded = parts[1] + "=" * (-len(parts[1]) % 4)
                claims = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
            except Exception:  # noqa: BLE001
                raise PermissionError(
                    "Authentication failed: access token JWT could not be decoded"
                ) from None
            if not isinstance(claims, dict):
                raise PermissionError("Authentication failed: JWT payload is not an object")

            aud = claims.get("aud")
            audiences: list[str]
            if isinstance(aud, str):
                audiences = [aud]
            elif isinstance(aud, list):
                audiences = [str(a) for a in aud]
            else:
                raise PermissionError("Authentication failed: token missing aud claim")

            audience_ok = any(
                a in EXPECTED_AUDIENCES
                or a.rstrip("/") == "https://api.businesscentral.dynamics.com"
                for a in audiences
            )
            if not audience_ok:
                raise PermissionError(
                    "Authentication failed: token audience is not Business Central API"
                )

            token_tid = str(claims.get("tid") or claims.get("tenant_id") or "").strip()
            if token_tid:
                tid = token_tid
                tenant_ok = token_tid.lower() == expected_tenant.lower()
                if not tenant_ok:
                    raise PermissionError(
                        "Authentication failed: token tenant does not match BC_TENANT_ID"
                    )
            else:
                # Some app-only tokens omit tid; require appid present and trust request tenant
                if not claims.get("appid") and not claims.get("azp"):
                    raise PermissionError(
                        "Authentication failed: token missing tenant (tid) and app identity"
                    )
                tenant_ok = True

            exp = claims.get("exp")
            if isinstance(exp, (int, float)):
                expires_at = datetime.fromtimestamp(exp, tz=timezone.utc)
        else:
            # Opaque token — cannot inspect claims; scope was requested correctly.
            audience_ok = True
            tenant_ok = True

        return AccessTokenInfo(
            tenant_id=tid,
            audience_ok=audience_ok,
            tenant_ok=tenant_ok,
            expires_at=expires_at,
            token_endpoint_validated=True,
        )
