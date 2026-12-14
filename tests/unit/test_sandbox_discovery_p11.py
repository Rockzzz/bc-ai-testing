"""P1.1 discovery hardening — host/path allowlists, redirects, redaction (mocked only)."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest

from bc_ai_testing.config.settings import Settings
from bc_ai_testing.config.validation import (
    assert_no_secrets_in_payload,
    redact_exception_chain,
    redact_secrets,
)
from bc_ai_testing.core.discovery_endpoints import (
    DiscoveryEndpointKind,
    assert_discovery_endpoint,
    build_admin_environment_url,
    build_companies_url,
    build_entra_token_url,
)
from bc_ai_testing.core.entra_auth import EntraClientCredentialsAuth
from bc_ai_testing.core.environment_type import StaticEnvironmentTypeVerifier
from bc_ai_testing.core.readonly_transport import ReadOnlyHttpClient
from bc_ai_testing.core.sandbox_discovery import SandboxDiscoveryService
from bc_ai_testing.models.discovery import DiscoveryStatus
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
        bc_admin_api_version="v2.28",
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


# ---------------------------------------------------------------------------
# Host + path allowlists
# ---------------------------------------------------------------------------


def test_companies_url_bound_to_exact_tenant_and_environment(tmp_path) -> None:
    settings = _settings(tmp_path)
    url = build_companies_url(settings)
    assert TEST_TENANT in url
    assert TEST_ENV_ID in url
    assert_discovery_endpoint(url, DiscoveryEndpointKind.COMPANIES, settings)


def test_rejects_companies_url_with_wrong_tenant(tmp_path) -> None:
    settings = _settings(tmp_path)
    evil = (
        "https://api.businesscentral.dynamics.com/v2.0/"
        "99999999-9999-9999-9999-999999999999/"
        f"{TEST_ENV_ID}/api/v2.0/companies"
    )
    with pytest.raises(PermissionError, match="tenant"):
        assert_discovery_endpoint(evil, DiscoveryEndpointKind.COMPANIES, settings)


def test_rejects_companies_url_with_wrong_environment(tmp_path) -> None:
    settings = _settings(tmp_path)
    evil = (
        f"https://api.businesscentral.dynamics.com/v2.0/{TEST_TENANT}/"
        "other-sandbox/api/v2.0/companies"
    )
    with pytest.raises(PermissionError, match="environment"):
        assert_discovery_endpoint(evil, DiscoveryEndpointKind.COMPANIES, settings)


def test_rejects_unallowlisted_api_path(tmp_path) -> None:
    settings = _settings(tmp_path)
    evil = "https://api.businesscentral.dynamics.com/v2.0/evil/path"
    with pytest.raises(PermissionError, match="not allowed"):
        assert_discovery_endpoint(evil, DiscoveryEndpointKind.COMPANIES, settings)


def test_rejects_unallowlisted_host(tmp_path) -> None:
    settings = _settings(tmp_path)
    evil = f"https://evil.example/v2.0/{TEST_TENANT}/{TEST_ENV_ID}/api/v2.0/companies"
    with pytest.raises(PermissionError, match="not allowlisted|Host"):
        assert_discovery_endpoint(evil, DiscoveryEndpointKind.COMPANIES, settings)


def test_admin_and_entra_urls_exact(tmp_path) -> None:
    settings = _settings(tmp_path)
    admin = build_admin_environment_url(settings)
    token = build_entra_token_url(settings)
    assert_discovery_endpoint(admin, DiscoveryEndpointKind.ADMIN_ENVIRONMENT, settings)
    assert_discovery_endpoint(token, DiscoveryEndpointKind.ENTRA_TOKEN, settings)
    assert token.startswith("https://login.microsoftonline.com/")
    assert TEST_TENANT in token


@pytest.mark.asyncio
async def test_readonly_client_path_validator_rejects_wrong_path(tmp_path) -> None:
    settings = _settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        client = ReadOnlyHttpClient(
            allowed_hosts=["api.businesscentral.dynamics.com"],
            http_client=http,
            path_validator=lambda u: assert_discovery_endpoint(
                u, DiscoveryEndpointKind.COMPANIES, settings
            ),
        )
        with pytest.raises(PermissionError, match="not allowed|tenant|environment"):
            await client.get("https://api.businesscentral.dynamics.com/admin/v2.28/other")


# ---------------------------------------------------------------------------
# Redirects (Entra + BC)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_entra_token_redirect_rejected(tmp_path) -> None:
    settings = _settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example/token"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        auth = EntraClientCredentialsAuth(settings, http_client=http)
        with pytest.raises(PermissionError, match="redirect"):
            await auth.acquire_token()


# ---------------------------------------------------------------------------
# Secret redaction including exception traces
# ---------------------------------------------------------------------------


def test_redacts_form_urlencoded_client_secret() -> None:
    leaked = (
        "HTTPError: POST https://login.microsoftonline.com/t/oauth2/v2.0/token "
        "client_secret=unit-test-bc-client-secret&grant_type=client_credentials"
    )
    redacted = redact_secrets(leaked)
    assert "unit-test-bc-client-secret" not in redacted
    assert "client_secret=[REDACTED]" in redacted


def test_redact_exception_chain_scrubs_cause() -> None:
    try:
        try:
            raise RuntimeError("client_secret=leaked-secret-value&scope=x")
        except RuntimeError as inner:
            raise PermissionError("outer failure") from inner
    except PermissionError as exc:
        flat = redact_exception_chain(exc)
    assert "leaked-secret-value" not in flat
    assert "client_secret=[REDACTED]" in flat


def test_assert_no_secrets_rejects_form_body_leak() -> None:
    with pytest.raises(PermissionError, match="credentials"):
        assert_no_secrets_in_payload({"err": "client_secret=still-visible-secret"})


@pytest.mark.asyncio
async def test_auth_transport_error_does_not_chain_secret_cause(tmp_path) -> None:
    settings = _settings(tmp_path)

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.RequestError(
            "boom client_secret=unit-test-bc-client-secret in body",
            request=request,
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        auth = EntraClientCredentialsAuth(settings, http_client=http)
        with pytest.raises(PermissionError) as caught:
            await auth.acquire_token()
    assert caught.value.__cause__ is None
    assert "unit-test-bc-client-secret" not in str(caught.value)


# ---------------------------------------------------------------------------
# Discovery uses GET-only + exact binding
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_discovery_rejects_wrong_host_even_with_get(tmp_path) -> None:
    settings = _settings(
        tmp_path,
        bc_base_url="https://evil.example",
        allowed_api_hosts=["evil.example"],
    )
    # Host may be allowlisted in settings, but path template still requires BC shape —
    # force host failure by restoring API host allowlist while keeping evil base.
    settings = _settings(
        tmp_path,
        bc_base_url="https://evil.example",
        allowed_api_hosts=["api.businesscentral.dynamics.com"],
    )
    token = _jwt()

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "oauth2" in str(request.url):
            return httpx.Response(200, json={"access_token": token, "token_type": "Bearer"})
        return httpx.Response(200, json={"value": []})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        service = SandboxDiscoveryService(
            settings=settings,
            auth=EntraClientCredentialsAuth(settings, http_client=http),
            type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
            readonly_client=ReadOnlyHttpClient(
                allowed_hosts=["api.businesscentral.dynamics.com"],
                http_client=http,
                path_validator=lambda u: assert_discovery_endpoint(
                    u, DiscoveryEndpointKind.COMPANIES, settings
                ),
            ),
        )
        report = await service.discover()
    assert report.status == DiscoveryStatus.BLOCKED
    assert any(
        "allowlisted" in e.lower() or "host" in e.lower() or "HTTPS" in e or "endpoint" in e.lower()
        for e in report.errors
    )


@pytest.mark.asyncio
async def test_successful_discovery_records_endpoint_validation(tmp_path) -> None:
    settings = _settings(tmp_path)
    token = _jwt()

    async def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if request.method == "POST" and "oauth2" in url:
            return httpx.Response(200, json={"access_token": token, "token_type": "Bearer"})
        if request.method == "GET" and url.rstrip("/") == build_companies_url(settings).rstrip("/"):
            return httpx.Response(
                200,
                json={
                    "value": [
                        {
                            "id": TEST_COMPANY_ID,
                            "name": "TEST CO",
                            "displayName": "TEST CO",
                        }
                    ]
                },
            )
        if request.method != "GET":
            return httpx.Response(405, text="method not allowed")
        return httpx.Response(404, text=url)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport, follow_redirects=False) as http:
        service = SandboxDiscoveryService(
            settings=settings,
            auth=EntraClientCredentialsAuth(settings, http_client=http),
            type_verifier=StaticEnvironmentTypeVerifier({TEST_ENV_ID: "Sandbox"}),
            readonly_client=ReadOnlyHttpClient(
                allowed_hosts=["api.businesscentral.dynamics.com"],
                http_client=http,
                path_validator=lambda u: assert_discovery_endpoint(
                    u, DiscoveryEndpointKind.COMPANIES, settings
                ),
            ),
        )
        report = await service.discover()

    assert report.status == DiscoveryStatus.SUCCESS
    assert report.endpoint_validation.get("companies_path_validated") is True
    assert report.endpoint_validation.get("companies_url_bound_to_tenant") == TEST_TENANT
    assert report.endpoint_validation.get("companies_url_bound_to_environment") == TEST_ENV_ID
    assert report.endpoint_validation.get("transport") == "GET-only"
    assert report.authentication.get("token_endpoint_validated") is True
    assert report.environment.get("configured_tenant_id") == TEST_TENANT
