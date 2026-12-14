"""Live Microsoft environment-type verification (Admin Center API).

Allowlisted IDs alone are not proof. Writes require Microsoft to classify the
environment as Sandbox via the Admin Center Environments API:

  GET /admin/{apiVersion}/applications/BusinessCentral/environments/{environmentName}

Security rules (P0.4):
- Requested identity is the configured environment ID (not a display-name alias).
- Response ``name`` must equal the requested environment ID.
- Response ``aadTenantId`` must equal configured ``BC_TENANT_ID``.
- Response ``type`` must be exactly ``Sandbox`` or ``Production`` (writes then
  require Sandbox via EnvironmentGuard).
- Redirects, unexpected structures and missing identity fields fail closed.
- Token requests use scope ``https://api.businesscentral.dynamics.com/.default``.
  When the access token is a JWT, the ``aud`` claim is checked for the BC API audience.

Required Entra app permission (application):
  Dynamics 365 Business Central → AdminCenter.ReadWrite.All

Docs:
  https://learn.microsoft.com/dynamics365/business-central/dev-itpro/administration/administration-center-api
  https://learn.microsoft.com/dynamics365/business-central/dev-itpro/administration/administration-center-api_environments
"""

from __future__ import annotations

import base64
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

import httpx

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.config.validation import redact_secrets, safe_permission_error
from bc_ai_testing.core.discovery_endpoints import (
    DiscoveryEndpointKind,
    assert_discovery_endpoint,
    build_admin_environment_url,
    build_entra_token_url,
)
from bc_ai_testing.core.environment_guard import EnvironmentKind
from bc_ai_testing.secrets.credential_store import CredentialStore

ALLOWED_ENVIRONMENT_TYPES = frozenset({"Sandbox", "Production"})

ADMIN_CENTER_TOKEN_SCOPE = "https://api.businesscentral.dynamics.com/.default"
ADMIN_CENTER_APP_PERMISSION = "AdminCenter.ReadWrite.All"
EXPECTED_TOKEN_AUDIENCE_MARKERS = frozenset(
    {
        "https://api.businesscentral.dynamics.com",
        "https://api.businesscentral.dynamics.com/",
        "https://api.businesscentral.dynamics.com/.default",
    }
)


@dataclass(frozen=True)
class EnvironmentTypeResult:
    environment_name: str
    type_name: str
    kind: EnvironmentKind
    raw: dict[str, Any] | None = None
    aad_tenant_id: str | None = None


class EnvironmentTypeVerifier(ABC):
    """Independent classification of a BC environment."""

    @abstractmethod
    async def verify(self, environment_name: str) -> EnvironmentTypeResult:
        """Return Microsoft's classification or raise PermissionError (fail closed)."""


class StaticEnvironmentTypeVerifier(EnvironmentTypeVerifier):
    """Test/double: map environment ID → type. Unknown IDs fail closed."""

    def __init__(self, mapping: dict[str, str]) -> None:
        self._mapping = {k: v for k, v in mapping.items()}

    async def verify(self, environment_name: str) -> EnvironmentTypeResult:
        type_name = self._mapping.get(environment_name)
        if not type_name:
            raise PermissionError(
                f"Environment type verification failed: no classification for {environment_name!r}"
            )
        if type_name not in ALLOWED_ENVIRONMENT_TYPES:
            raise PermissionError(
                f"Environment type verification failed: unsupported type {type_name!r}"
            )
        return EnvironmentTypeResult(
            environment_name=environment_name,
            type_name=type_name,
            kind=_kind_from_type(type_name),
        )


class AdminCenterEnvironmentTypeVerifier(EnvironmentTypeVerifier):
    """Calls the Business Central Admin Center Environments API (fail closed)."""

    def __init__(
        self,
        settings: Settings,
        credentials: CredentialStore | None = None,
        http_client: httpx.AsyncClient | None = None,
        *,
        token_provider: Any | None = None,
        enforce_discovery_endpoint: bool = False,
    ) -> None:
        self._settings = settings
        self._credentials = credentials or CredentialStore(settings)
        self._http = http_client
        self._token: str | None = None
        self._token_provider = token_provider
        self._enforce_discovery_endpoint = enforce_discovery_endpoint

    async def verify(self, environment_name: str) -> EnvironmentTypeResult:
        environment_id = environment_name.strip()
        if not environment_id:
            raise PermissionError(
                "Environment type verification failed: empty environment ID"
            )

        configured_env = (self._settings.bc_environment_id or "").strip()
        if configured_env and environment_id != configured_env:
            raise PermissionError(
                "Environment type verification failed: requested environment ID "
                f"{environment_id!r} does not match configured BC_ENVIRONMENT_ID "
                f"{configured_env!r}. Writes are blocked."
            )

        token = await self._get_token()
        self._assert_token_audience(token)

        url = build_admin_environment_url(self._settings)
        if self._enforce_discovery_endpoint or configured_env:
            # Bind Admin Center GET to the exact configured environment path.
            assert_discovery_endpoint(
                url, DiscoveryEndpointKind.ADMIN_ENVIRONMENT, self._settings
            )
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

        try:
            if self._http is not None:
                response = await self._http.get(
                    url, headers=headers, follow_redirects=False
                )
            else:
                async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
                    response = await client.get(url, headers=headers)
        except httpx.TimeoutException:
            raise safe_permission_error(
                "Environment type verification failed: Admin Center request timed out. "
                "Writes are blocked (fail closed)."
            ) from None
        except httpx.HTTPError as exc:
            raise safe_permission_error(
                "Environment type verification failed (transport error): "
                f"{redact_secrets(str(exc))}. Writes are blocked (fail closed)."
            ) from None

        status = response.status_code
        if 300 <= status < 400:
            raise PermissionError(
                f"Environment type verification failed: unexpected redirect "
                f"(HTTP {status}). Writes are blocked (fail closed)."
            )
        if status in {401, 403}:
            raise PermissionError(
                f"Environment type verification failed: Admin Center returned HTTP {status} "
                f"(unauthorized/forbidden) for environment ID {environment_id!r}. "
                f"Ensure the Entra app has {ADMIN_CENTER_APP_PERMISSION} and is authorized "
                "in the Business Central Admin Center. Writes are blocked."
            )
        if status == 404:
            raise PermissionError(
                f"Environment type verification failed: environment ID {environment_id!r} "
                "was not found in Admin Center (HTTP 404). Writes are blocked."
            )
        if status >= 500:
            raise PermissionError(
                f"Environment type verification failed: Admin Center server error "
                f"(HTTP {status}) for {environment_id!r}. Writes are blocked."
            )
        if status >= 400:
            raise PermissionError(
                f"Environment type verification failed (HTTP {status}) for "
                f"{environment_id!r}. Writes are blocked until Microsoft confirms Sandbox."
            )

        try:
            payload = response.json()
        except Exception:  # noqa: BLE001
            raise PermissionError(
                "Environment type verification failed: response was not valid JSON. "
                "Writes are blocked."
            ) from None

        if not isinstance(payload, dict):
            raise PermissionError(
                "Environment type verification failed: response root must be a JSON object. "
                "Writes are blocked."
            )

        return self._parse_and_validate(environment_id, payload)

    def _parse_and_validate(
        self,
        environment_id: str,
        payload: dict[str, Any],
    ) -> EnvironmentTypeResult:
        returned_name = str(payload.get("name") or "").strip()
        if not returned_name:
            raise PermissionError(
                "Environment type verification failed: response missing required "
                f"'name' (environment ID) field for requested {environment_id!r}"
            )
        if returned_name != environment_id:
            raise PermissionError(
                "Environment type verification failed: environment ID mismatch — "
                f"requested {environment_id!r}, Admin Center returned {returned_name!r}. "
                "Writes are blocked."
            )

        if "type" not in payload:
            raise PermissionError(
                "Environment type verification failed: response missing required 'type' field. "
                "Writes are blocked."
            )
        type_name = payload.get("type")
        if not isinstance(type_name, str) or not type_name.strip():
            raise PermissionError(
                "Environment type verification failed: 'type' must be a non-empty string. "
                "Writes are blocked."
            )
        type_name = type_name.strip()
        if type_name not in ALLOWED_ENVIRONMENT_TYPES:
            raise PermissionError(
                f"Environment type verification failed: unsupported type {type_name!r}. "
                f"Expected one of {sorted(ALLOWED_ENVIRONMENT_TYPES)}. Writes are blocked."
            )

        aad_tenant = payload.get("aadTenantId")
        if aad_tenant is None or str(aad_tenant).strip() == "":
            raise PermissionError(
                "Environment type verification failed: response missing required "
                "'aadTenantId'. Writes are blocked."
            )
        aad_tenant_id = str(aad_tenant).strip()
        configured_tenant = (self._settings.bc_tenant_id or "").strip()
        if not configured_tenant:
            raise PermissionError(
                "Environment type verification failed: BC_TENANT_ID is not configured. "
                "Writes are blocked."
            )
        if aad_tenant_id.lower() != configured_tenant.lower():
            raise PermissionError(
                "Environment type verification failed: aadTenantId / tenant ID mismatch — "
                "Admin Center tenant does not match configured BC_TENANT_ID. Writes are blocked."
            )

        return EnvironmentTypeResult(
            environment_name=returned_name,
            type_name=type_name,
            kind=_kind_from_type(type_name),
            raw=payload,
            aad_tenant_id=aad_tenant_id,
        )

    def _assert_token_audience(self, token: str) -> None:
        """Best-effort JWT audience check when the token is a JWT (unsigned decode)."""
        parts = token.split(".")
        if len(parts) != 3:
            # Opaque tokens cannot be audience-inspected here; scope was requested correctly.
            return
        try:
            padded = parts[1] + "=" * (-len(parts[1]) % 4)
            payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        except Exception:  # noqa: BLE001
            raise PermissionError(
                "Environment type verification failed: access token JWT payload could not "
                "be decoded for audience validation. Writes are blocked."
            ) from None
        if not isinstance(payload, dict):
            raise PermissionError(
                "Environment type verification failed: access token JWT payload is not an object"
            )
        aud = payload.get("aud")
        audiences: list[str]
        if isinstance(aud, str):
            audiences = [aud]
        elif isinstance(aud, list):
            audiences = [str(a) for a in aud]
        else:
            raise PermissionError(
                "Environment type verification failed: access token missing aud claim. "
                "Writes are blocked."
            )
        if not any(
            a in EXPECTED_TOKEN_AUDIENCE_MARKERS
            or a.rstrip("/") == "https://api.businesscentral.dynamics.com"
            for a in audiences
        ):
            raise PermissionError(
                "Environment type verification failed: access token audience is not "
                "Business Central Admin/API. Writes are blocked."
            )

    async def _get_token(self) -> str:
        if self._token_provider is not None:
            token = await self._token_provider()
            return str(token)
        if self._token:
            return self._token
        client_id = self._settings.bc_client_id
        if not client_id:
            raise PermissionError(
                "Environment type verification failed: BC_CLIENT_ID is not configured"
            )
        try:
            client_secret = self._credentials.require_secret("bc-client-secret")
        except LookupError:
            raise PermissionError(
                "Environment type verification failed: bc-client-secret missing from keyring"
            ) from None
        tenant = self._settings.bc_tenant_id
        if not tenant:
            raise PermissionError(
                "Environment type verification failed: BC_TENANT_ID is not configured"
            )
        token_url = build_entra_token_url(self._settings)
        assert_discovery_endpoint(
            token_url, DiscoveryEndpointKind.ENTRA_TOKEN, self._settings
        )
        data = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": ADMIN_CENTER_TOKEN_SCOPE,
        }
        try:
            async with httpx.AsyncClient(timeout=30.0, follow_redirects=False) as client:
                response = await client.post(token_url, data=data)
                if 300 <= response.status_code < 400:
                    raise PermissionError(
                        "Environment type verification failed: token endpoint redirect. "
                        "Writes are blocked."
                    )
                if response.status_code in {401, 403}:
                    raise PermissionError(
                        f"Environment type verification failed: token endpoint returned "
                        f"HTTP {response.status_code}. Writes are blocked."
                    )
                if response.status_code >= 400:
                    raise PermissionError(
                        f"Environment type verification failed: token endpoint HTTP "
                        f"{response.status_code}. Writes are blocked."
                    )
                payload = response.json()
        except PermissionError:
            raise
        except httpx.TimeoutException:
            raise safe_permission_error(
                "Environment type verification failed: token request timed out. "
                "Writes are blocked."
            ) from None
        except Exception as exc:  # noqa: BLE001
            raise safe_permission_error(
                "Environment type verification failed (token error): "
                f"{redact_secrets(str(exc))}"
            ) from None
        access = payload.get("access_token") if isinstance(payload, dict) else None
        if not access:
            raise PermissionError(
                "Environment type verification failed: token response missing access_token. "
                "Writes are blocked."
            )
        self._token = str(access)
        return self._token


def _kind_from_type(type_name: str) -> EnvironmentKind:
    if type_name == "Sandbox":
        return EnvironmentKind.SANDBOX
    if type_name == "Production":
        return EnvironmentKind.PRODUCTION
    return EnvironmentKind.UNKNOWN
