"""Read-only HTTP transport policy — GET only at every BC/Admin boundary (P1/P1.1).

Token acquisition against login.microsoftonline.com is out of scope here and
handled by ``entra_auth``. All Business Central and Admin Center data-plane
calls must go through this policy.

P1.1: host allowlist alone is not enough — callers must also validate exact
API paths via ``discovery_endpoints.assert_discovery_endpoint`` before GET.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

from bc_ai_testing.config.validation import (
    mask_tenant_url,
    redact_secrets,
    safe_permission_error,
)

ALLOWED_READ_METHODS = frozenset({"GET", "HEAD"})
FORBIDDEN_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE", "CONNECT", "TRACE"})


class ReadOnlyTransportPolicy:
    """Reject every non-GET request before any network I/O."""

    def assert_method_allowed(self, method: str) -> None:
        upper = (method or "").upper()
        if upper in FORBIDDEN_WRITE_METHODS or upper not in ALLOWED_READ_METHODS:
            raise PermissionError(
                f"Read-only transport policy rejected {upper or '(empty)'} request. "
                "Sandbox discovery allows GET only — POST/PATCH/PUT/DELETE are blocked."
            )

    def assert_url_safe(self, url: str, *, allowed_hosts: set[str]) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"https"}:
            raise PermissionError(
                f"Read-only discovery requires HTTPS (got {parsed.scheme or 'missing'})"
            )
        host = (parsed.hostname or "").lower()
        if not host or host not in {h.lower() for h in allowed_hosts}:
            raise PermissionError(
                f"Host '{host or '(empty)'}' is not allowlisted for read-only discovery"
            )


class ReadOnlyHttpClient:
    """httpx wrapper that hard-fails on non-GET methods and follows no redirects."""

    def __init__(
        self,
        *,
        allowed_hosts: list[str],
        timeout: float = 30.0,
        http_client: httpx.AsyncClient | None = None,
        policy: ReadOnlyTransportPolicy | None = None,
        path_validator: Callable[[str], None] | None = None,
    ) -> None:
        self._allowed_hosts = {h.lower() for h in allowed_hosts}
        self._timeout = timeout
        self._http = http_client
        self._policy = policy or ReadOnlyTransportPolicy()
        self._path_validator = path_validator

    async def get(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        return await self.request("GET", url, headers=headers, params=params)

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json: Any = None,
        content: Any = None,
    ) -> httpx.Response:
        self._policy.assert_method_allowed(method)
        if json is not None or content is not None:
            raise PermissionError(
                "Read-only transport rejects request bodies — discovery is GET-only"
            )
        self._policy.assert_url_safe(url, allowed_hosts=self._allowed_hosts)
        if self._path_validator is not None:
            self._path_validator(url)

        safe_headers = dict(headers or {})
        # Never log Authorization; callers must not print responses with tokens.
        try:
            if self._http is not None:
                response = await self._http.request(
                    method.upper(),
                    url,
                    headers=safe_headers,
                    params=params,
                    follow_redirects=False,
                )
            else:
                async with httpx.AsyncClient(
                    timeout=self._timeout, follow_redirects=False
                ) as client:
                    response = await client.request(
                        method.upper(),
                        url,
                        headers=safe_headers,
                        params=params,
                    )
        except httpx.TimeoutException:
            raise safe_permission_error(
                f"Read-only request timed out for {mask_tenant_url(url)}"
            ) from None
        except httpx.HTTPError as exc:
            raise safe_permission_error(
                f"Read-only request transport error for {mask_tenant_url(url)}: "
                f"{redact_secrets(str(exc))}"
            ) from None

        if 300 <= response.status_code < 400:
            raise PermissionError(
                f"Read-only discovery rejected redirect (HTTP {response.status_code}) "
                f"for {mask_tenant_url(url)}. Fail closed."
            )
        return response

    async def post(self, *args: Any, **kwargs: Any) -> httpx.Response:
        raise PermissionError("Read-only transport policy rejected POST request")

    async def put(self, *args: Any, **kwargs: Any) -> httpx.Response:
        raise PermissionError("Read-only transport policy rejected PUT request")

    async def patch(self, *args: Any, **kwargs: Any) -> httpx.Response:
        raise PermissionError("Read-only transport policy rejected PATCH request")

    async def delete(self, *args: Any, **kwargs: Any) -> httpx.Response:
        raise PermissionError("Read-only transport policy rejected DELETE request")
