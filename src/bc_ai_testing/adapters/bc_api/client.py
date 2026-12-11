"""HTTP client for Business Central REST APIs."""

from __future__ import annotations

from typing import Any

import httpx

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.secrets.credential_store import CredentialStore


class BusinessCentralClient:
    """Minimal OAuth client-credentials BC API client."""

    def __init__(
        self,
        settings: Settings | None = None,
        credentials: CredentialStore | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._credentials = credentials or CredentialStore(self._settings)
        self._token: str | None = None

    @property
    def company_base(self) -> str:
        s = self._settings
        return (
            f"{s.bc_base_url.rstrip('/')}/v2.0/{s.bc_tenant_id}/"
            f"{s.bc_environment}/api/{s.bc_api_version}/"
            f"companies({s.bc_company_id})"
        )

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
    ) -> dict[str, Any]:
        token = await self.get_token()
        url = path if path.startswith("http") else f"{self.company_base}/{path.lstrip('/')}"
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
                    f"BC API {method.upper()} {url} failed "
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
