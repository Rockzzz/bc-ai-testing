"""P1 read-only sandbox discovery — mocked only, no real BC/MASQ calls."""

from __future__ import annotations

import base64
import json
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.config.validation import redact_secrets
from bc_ai_testing.core.entra_auth import EntraClientCredentialsAuth
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.core.readonly_transport import ReadOnlyHttpClient, ReadOnlyTransportPolicy
from bc_ai_testing.core.sandbox_discovery import SandboxDiscoveryService
from bc_ai_testing.models.discovery import DiscoveryStatus
from bc_ai_testing.secrets.credential_store import CredentialStore
from tests.conftest import TEST_COMPANY_ID, TEST_ENV_ID, TEST_TENANT

import keyring


@pytest.fixture(autouse=True)
def _seed_bc_client_secret() -> None:
    keyring.set_password("bc-ai-testing", "bc-client-secret", "unit-test-bc-client-secret")


def _settings(tmp_path, **overrides: Any) -> Settings:
    base = dict(
        data_dir=tmp_path / "data",
        bc_tenant_id=TEST_TENANT,
        bc_environment_id=TEST_ENV_ID,
        bc_environment="Sandbox Display",
        bc_company_id=TEST_COMPANY_ID,
        bc_company_name="TEST CO",
        bc_client_id="test-client-id",
        bc_base_url="https://api.businesscentral.dynamics.com",
        bc_api_version="v2.0",
        allowed_tenant_ids=[TEST_TENANT],
        allowed_environment_ids=[TEST_ENV_ID],
        allowed_company_ids=[TEST_COMPANY_ID],
        sandbox_environment_ids=[TEST_ENV_ID],
        allowed_api_hosts=["api.businesscentral.dynamics.com"],
        test_allow_posting=False,
        require_live_environment_type=True,
        bc_credential_service="bc-ai-testing",
    )
    base.update(overrides)
    return Settings(**base)


def _jwt(*, aud: str = "https://api.businesscentral.dynamics.com", tid: str = TEST_TENANT) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(
        json.dumps({"aud": aud, "tid": tid, "appid": "app", "exp": 9999999999}).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.sig"


def _token_handler(access_token: str, status: int = 200):
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "oauth2" in str(request.url):
            if status >= 400:
                return httpx.Response(status, json={"error": "invalid_client"})
            return httpx.Response(
                200,
                json={"access_token": access_token, "token_type": "Bearer", "expires_in": 3600},
            )
        return httpx.Response(404, text="unexpected")

    return handler


# ---------------------------------------------------------------------------
# Read-only transport
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_readonly_transport_rejects_writes(method: str) -> None:
    policy = ReadOnlyTransportPolicy()
    with pytest.raises(PermissionError, match="Read-only"):
        policy.assert_method_allowed(method)
    client = ReadOnlyHttpClient(allowed_hosts=["api.businesscentral.dynamics.com"])
    with pytest.raises(PermissionError, match="Read-only|rejected"):
        await getattr(client, method.lower())("https://api.businesscentral.dynamics.com/v2.0/x")


@pytest.mark.asyncio
async def test_readonly_transport_rejects_redirect() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example/"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        client = ReadOnlyHttpClient(
            allowed_hosts=["api.businesscentral.dynamics.com"],
            http_client=http,
        )
        with pytest.raises(PermissionError, match="redirect"):
            await client.get("https://api.businesscentral.dynamics.com/v2.0/x")


@pytest.mark.asyncio
async def test_readonly_transport_timeout() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("slow")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        client = ReadOnlyHttpClient(
            allowed_hosts=["api.businesscentral.dynamics.com"],
            http_client=http,
        )
        with pytest.raises(PermissionError, match="timed out"):
            await client.get("https://api.businesscentral.dynamics.com/v2.0/x")


# ---------------------------------------------------------------------------
# Entra authentication
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_successful_authentication(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt()
    transport = httpx.MockTransport(_token_handler(token))
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        auth = EntraClientCredentialsAuth(settings, http_client=http)
        access, info = await auth.acquire_token()
    assert access == token
    assert info.audience_ok is True
    assert info.tenant_ok is True
    safe = info.to_report_dict()
    assert safe["access_token"] == "[REDACTED]"
    assert "eyJ" not in json.dumps(safe)


@pytest.mark.asyncio
async def test_invalid_credentials(tmp_path) -> None:
    settings = _settings(tmp_path)
    transport = httpx.MockTransport(_token_handler("x", status=401))
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        auth = EntraClientCredentialsAuth(settings, http_client=http)
        with pytest.raises(PermissionError, match="invalid credentials"):
            await auth.acquire_token()


@pytest.mark.asyncio
async def test_wrong_token_audience(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt(aud="https://graph.microsoft.com")
    transport = httpx.MockTransport(_token_handler(token))
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        auth = EntraClientCredentialsAuth(settings, http_client=http)
        with pytest.raises(PermissionError, match="audience"):
            await auth.acquire_token()


@pytest.mark.asyncio
async def test_wrong_token_tenant(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt(tid="99999999-9999-9999-9999-999999999999")
    transport = httpx.MockTransport(_token_handler(token))
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        auth = EntraClientCredentialsAuth(settings, http_client=http)
        with pytest.raises(PermissionError, match="tenant"):
            await auth.acquire_token()


@pytest.mark.asyncio
async def test_missing_client_secret(tmp_path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    store = CredentialStore(settings)
    monkeypatch.setattr(store, "require_secret", lambda _n: (_ for _ in ()).throw(LookupError("x")))
    auth = EntraClientCredentialsAuth(settings, credentials=store)
    with pytest.raises(PermissionError, match="bc-client-secret"):
        await auth.acquire_token()


# ---------------------------------------------------------------------------
# Full discovery (mocked)
# ---------------------------------------------------------------------------


def _companies_payload() -> dict:
    return {
        "value": [
            {"id": TEST_COMPANY_ID, "name": "TEST CO", "displayName": "TEST CO"},
            {"id": "33333333-3333-3333-3333-333333333333", "name": "Other", "displayName": "Other"},
        ]
    }


@pytest.mark.asyncio
async def test_successful_sandbox_discovery(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt()

    async def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request.method == "POST" and "oauth2" in url:
            return httpx.Response(200, json={"access_token": token, "token_type": "Bearer"})
        if request.method == "GET" and "/companies" in url:
            return httpx.Response(200, json=_companies_payload())
        if request.method != "GET":
            return httpx.Response(405, text="method not allowed")
        return httpx.Response(404, text=url)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        auth = EntraClientCredentialsAuth(settings, http_client=http)
        readonly = ReadOnlyHttpClient(
            allowed_hosts=["api.businesscentral.dynamics.com"],
            http_client=http,
        )
        service = SandboxDiscoveryService(
            settings=settings,
            auth=auth,
            type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
            readonly_client=readonly,
        )
        report = await service.discover()

    assert report.status == DiscoveryStatus.SUCCESS
    assert report.read_only is True
    assert report.test_allow_posting is False
    assert report.authentication["status"] == "authenticated"
    assert report.authentication["access_token"] == "[REDACTED]"
    assert report.environment["type"] == "Sandbox"
    assert len(report.companies) == 2
    assert report.allowlist_validation["ok"] is True
    blob = json.dumps(report.to_safe_dict())
    assert "eyJ" not in blob
    assert token not in blob


@pytest.mark.asyncio
async def test_production_environment_blocked(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt()
    transport = httpx.MockTransport(_token_handler(token))
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        service = SandboxDiscoveryService(
            settings=settings,
            auth=EntraClientCredentialsAuth(settings, http_client=http),
            type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Production"}),
            readonly_client=ReadOnlyHttpClient(
                allowed_hosts=["api.businesscentral.dynamics.com"], http_client=http
            ),
        )
        report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert any("Production" in e or "Sandbox" in e or "sandbox" in e.lower() for e in report.errors)


@pytest.mark.asyncio
async def test_environment_id_mismatch_blocked(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt()
    transport = httpx.MockTransport(_token_handler(token))

    class MismatchVerifier(StaticEnvironmentTypeVerifier):
        async def verify(self, environment_name: str):
            result = await super().verify(environment_name)
            # Simulate Admin Center returning a different environment name
            from bc_ai_testing.core.environment_type import EnvironmentTypeResult
            from bc_ai_testing.core.environment_guard import EnvironmentKind

            return EnvironmentTypeResult(
                environment_name="other-env",
                type_name="Sandbox",
                kind=EnvironmentKind.SANDBOX,
            )

    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        service = SandboxDiscoveryService(
            settings=settings,
            auth=EntraClientCredentialsAuth(settings, http_client=http),
            type_verifier=MismatchVerifier({TEST_ENV_ID: "Sandbox"}),
            readonly_client=ReadOnlyHttpClient(
                allowed_hosts=["api.businesscentral.dynamics.com"], http_client=http
            ),
        )
        report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert any("mismatch" in e.lower() for e in report.errors)


@pytest.mark.asyncio
async def test_company_allowlist_mismatch(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        bc_company_id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        allowed_company_ids=["bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"],
    )
    token = _jwt()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "oauth2" in str(request.url):
            return httpx.Response(200, json={"access_token": token, "token_type": "Bearer"})
        if "/companies" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                            "name": "X",
                            "displayName": "X",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        # Bypass local sandbox allowlist failure on company — use matching sandbox env
        service = SandboxDiscoveryService(
            settings=settings,
            auth=EntraClientCredentialsAuth(settings, http_client=http),
            type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
            readonly_client=ReadOnlyHttpClient(
                allowed_hosts=["api.businesscentral.dynamics.com"], http_client=http
            ),
        )
        report = await service.discover()
    assert report.status != DiscoveryStatus.SUCCESS
    assert any("allowlist" in e.lower() or "ALLOWED_COMPANY" in e for e in report.errors)


@pytest.mark.asyncio
async def test_wrong_tenant_in_discovery_auth(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt(tid="00000000-0000-0000-0000-000000000000")
    transport = httpx.MockTransport(_token_handler(token))
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        service = SandboxDiscoveryService(
            settings=settings,
            auth=EntraClientCredentialsAuth(settings, http_client=http),
            type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
            readonly_client=ReadOnlyHttpClient(
                allowed_hosts=["api.businesscentral.dynamics.com"], http_client=http
            ),
        )
        report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert any("tenant" in e.lower() or "Authentication" in e for e in report.errors)


@pytest.mark.asyncio
async def test_api_failure_on_companies(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "oauth2" in str(request.url):
            return httpx.Response(200, json={"access_token": token, "token_type": "Bearer"})
        if "/companies" in str(request.url):
            return httpx.Response(503, text="unavailable")
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        service = SandboxDiscoveryService(
            settings=settings,
            auth=EntraClientCredentialsAuth(settings, http_client=http),
            type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
            readonly_client=ReadOnlyHttpClient(
                allowed_hosts=["api.businesscentral.dynamics.com"], http_client=http
            ),
        )
        report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert any("Company discovery" in e or "503" in e for e in report.errors)


@pytest.mark.asyncio
async def test_posting_flag_blocks_discovery(tmp_path) -> None:
    settings = _settings(tmp_path, test_allow_posting=True)
    service = SandboxDiscoveryService(
        settings=settings,
        type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
    )
    report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert any("TEST_ALLOW_POSTING" in e for e in report.errors)


def test_credential_redaction_in_logs_and_reports() -> None:
    sample = (
        "Authorization: Bearer "
        + _jwt()
        + " client_secret=super-secret-value access_token=abc"
    )
    redacted = redact_secrets(sample)
    assert "super-secret-value" not in redacted
    assert "eyJ" not in redacted or "[REDACTED" in redacted
    assert "Bearer [REDACTED]" in redacted or "[REDACTED_JWT]" in redacted


def test_discovery_service_blocks_write_methods(tmp_path) -> None:
    service = SandboxDiscoveryService(settings=_settings(tmp_path))
    with pytest.raises(PermissionError):
        service.assert_write_methods_blocked()


@pytest.mark.asyncio
async def test_redirect_during_company_discovery(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "oauth2" in str(request.url):
            return httpx.Response(200, json={"access_token": token, "token_type": "Bearer"})
        if "/companies" in str(request.url):
            return httpx.Response(301, headers={"Location": "https://evil.example/companies"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        service = SandboxDiscoveryService(
            settings=settings,
            auth=EntraClientCredentialsAuth(settings, http_client=http),
            type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
            readonly_client=ReadOnlyHttpClient(
                allowed_hosts=["api.businesscentral.dynamics.com"], http_client=http
            ),
        )
        report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert any("redirect" in e.lower() for e in report.errors)
