"""HTTP client for Business Central REST APIs."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.config.validation import mask_tenant_url
from bc_ai_testing.core.environment_guard import EnvironmentGuard
from bc_ai_testing.core.write_permit import require_mutating_permit
from bc_ai_testing.models.scenario import AdapterType
from bc_ai_testing.secrets.credential_store import CredentialStore


class BusinessCentralClient:
    """Minimal OAuth client-credentials BC API client.

    Always targets the configured tenant/environment/company. Absolute scenario
    URLs and unapproved hosts are rejected. Mutating methods require an
    operation-bound SafetyGate write permit.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        credentials: CredentialStore | None = None,
        environment_guard: EnvironmentGuard | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._credentials = credentials or CredentialStore(self._settings)
        self._env = environment_guard or EnvironmentGuard(self._settings)
        self._token: str | None = None
        self._active_fingerprint: str | None = None

    def bind_operation_fingerprint(self, fingerprint: str | None) -> None:
        """Optional: adapters may set the expected fingerprint for permit checks."""
        self._active_fingerprint = fingerprint

    @property
    def company_base(self) -> str:
        s = self._settings
        environment = s.bc_environment_id or s.bc_environment
        return (
            f"{s.bc_base_url.rstrip('/')}/v2.0/{s.bc_tenant_id}/"
            f"{environment}/api/{s.bc_api_version}/"
            f"companies({s.bc_company_id})"
        )

    def resolve_url(self, path: str) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            raise PermissionError(
                "Absolute URLs are rejected for BC API calls; "
                f"refused: {mask_tenant_url(path)}"
            )
        return f"{self.company_base}/{path.lstrip('/')}"

    async def get_token(self) -> str:
        if self._token:
            return self._token
        client_id = self._settings.bc_client_id
        if not client_id:
            raise RuntimeError("BC_CLIENT_ID is not configured")
        client_secret = self._credentials.require_secret("bc-client-secret")
        tenant = self._settings.bc_tenant_id
        token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
        data = {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": "https://api.businesscentral.dynamics.com/.default",
        }
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(token_url, data=data)
            response.raise_for_status()
            payload = response.json()
        self._token = payload["access_token"]
        return self._token

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        operation_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        s = self._settings
        fingerprint = operation_fingerprint or self._active_fingerprint
        if method.upper() in {"POST", "PUT", "PATCH", "DELETE"} and not fingerprint:
            raise PermissionError(
                "Mutating BC API calls require an operation fingerprint bound to the write permit"
            )
        require_mutating_permit(
            method,
            adapter=AdapterType.BC_API.value,
            operation_fingerprint=fingerprint,
            tenant_id=s.bc_tenant_id,
            environment_id=s.bc_environment_id,
            company_id=s.bc_company_id,
        )
        url = self.resolve_url(path)
        self._env.assert_api_host_allowed(url)
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        allowed = {h.lower() for h in self._settings.allowed_api_hosts}
        if host not in allowed:
            raise PermissionError(f"Unapproved API host: {host}")

        token = await self.get_token()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.request(
                method.upper(),
                url,
                params=params,
                json=json_body,
                headers=headers,
            )
            if response.status_code >= 400:
                raise RuntimeError(
                    f"BC API {method.upper()} {mask_tenant_url(url)} failed "
                    f"({response.status_code}): {response.text[:1000]}"
                )
            if response.status_code == 204 or not response.content:
                return {"status_code": response.status_code}
            return response.json()

    async def get(self, path: str, **kwargs: Any) -> dict[str, Any]:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self.request("POST", path, json_body=json_body)

    async def patch(self, path: str, json_body: dict[str, Any] | None = None) -> dict[str, Any]:
        return await self.request("PATCH", path, json_body=json_body)

    async def delete(self, path: str) -> dict[str, Any]:
        return await self.request("DELETE", path)
