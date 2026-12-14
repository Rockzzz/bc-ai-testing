"""Centralized pre-flight gate for every mutating adapter call.

Fail closed: a write is rejected unless ALL conditions hold.
"""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.config.validation import require_write_config
from bc_ai_testing.core.approval_manager import ApprovalManager
from bc_ai_testing.core.environment_guard import EnvironmentGuard, TargetIdentity
from bc_ai_testing.core.environment_type import EnvironmentTypeVerifier
from bc_ai_testing.core.policy_engine import OperationRisk, PolicyEngine
from bc_ai_testing.core.write_failures import WriteFailureKind, WriteTransportError, may_auto_release
from bc_ai_testing.core.write_permit import issue_write_permit, mutating_permit
from bc_ai_testing.models.plan import TestPlan, TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, OperationKind


@dataclass
class WriteIntent:
    """Everything the gate needs to authorize a potentially mutating call."""

    adapter: AdapterType
    operation: OperationKind
    params: dict[str, Any] = field(default_factory=dict)
    plan: TestPlan | None = None
    step: TestPlanStep | None = None
    request_url: str | None = None
    playwright_page_url: str | None = None
    al_endpoint: str | None = None


class SafetyGate:
    """Shared write gate used by BC API, AL Test, and Playwright adapters."""

    def __init__(
        self,
        settings: Settings | None = None,
        policy: PolicyEngine | None = None,
        environment_guard: EnvironmentGuard | None = None,
        approvals: ApprovalManager | None = None,
        type_verifier: EnvironmentTypeVerifier | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._policy = policy or PolicyEngine(self._settings)
        self._env = environment_guard or EnvironmentGuard(
            self._settings, type_verifier=type_verifier
        )
        self._approvals = approvals
        self._type_verifier = type_verifier

    def bind_approvals(self, approvals: ApprovalManager) -> None:
        self._approvals = approvals

    def configured_target(self) -> TargetIdentity:
        s = self._settings
        return TargetIdentity(
            tenant_id=s.bc_tenant_id,
            environment_id=s.bc_environment_id,
            company_id=s.bc_company_id,
            environment_display_name=s.bc_environment,
            company_name=s.bc_company_name,
        )

    async def assert_write_allowed(self, intent: WriteIntent) -> None:
        """Reject the write unless every P0/P0.1/P0.2 condition is satisfied."""
        mutating = self._policy.step_is_mutating(intent.operation, intent.params)
        if not mutating:
            if intent.request_url:
                self._assert_request_url_safe(intent.request_url, allow_relative=True)
            return

        require_write_config(self._settings)
        target = self.configured_target()
        self._env.assert_identity_allowlisted(target)
        self._env.assert_sandbox(target)
        await self._env.assert_live_sandbox_type(target)

        risk = self._policy.operation_risk(intent.operation, intent.params)
        if risk == OperationRisk.POSTING and not self._settings.test_allow_posting:
            raise PermissionError(
                f"Operation '{intent.operation.value}' posts financial or inventory "
                "transactions and TEST_ALLOW_POSTING is false"
            )
        if risk == OperationRisk.DESTRUCTIVE and not self._settings.test_allow_destructive:
            raise PermissionError(
                f"Operation '{intent.operation.value}' deletes a record and "
                "TEST_ALLOW_DESTRUCTIVE is false"
            )
        if risk == OperationRisk.IRREVERSIBLE and not self._settings.test_allow_irreversible:
            raise PermissionError(
                f"Operation '{intent.operation.value}' is difficult or impossible to "
                "reverse and TEST_ALLOW_IRREVERSIBLE is false"
            )

        if intent.adapter == AdapterType.BC_API:
            self._assert_bc_api_target(intent)
        elif intent.adapter == AdapterType.AL_TEST:
            self._assert_al_target(intent)
        elif intent.adapter == AdapterType.PLAYWRIGHT:
            self._assert_playwright_target(intent)

        if self._approvals is None:
            raise PermissionError("Safety gate has no approval manager bound — writes blocked")
        if intent.plan is None or intent.step is None:
            raise PermissionError("Mutating operations require plan/step context for approval binding")
        self._approvals.ensure_write_approved(intent.plan, intent.step)

    @asynccontextmanager
    async def write_session(self, intent: WriteIntent) -> AsyncIterator[None]:
        """Authorize, mark in-flight, issue mutating permit, then complete or recover.

        Auto-release is only allowed for typed failures that prove the request
        was never sent (P0.2 C3). Message-substring heuristics are not used.
        """
        mutating = self._policy.step_is_mutating(intent.operation, intent.params)
        if not mutating:
            await self.assert_write_allowed(intent)
            yield
            return

        await self.assert_write_allowed(intent)
        assert self._approvals is not None and intent.plan is not None and intent.step is not None
        self._approvals.begin_write(intent.plan, intent.step)
        # Re-fingerprint at permit issue time — payload mutation after approval fails closed
        live_fingerprint = self._approvals.fingerprint_for_step(intent.step)
        approved = self._approvals.find_step_approval(intent.plan, intent.step)
        if approved is None or approved.operation_fingerprint != live_fingerprint:
            self._approvals.leave_in_flight_uncertain(intent.plan, intent.step)
            raise PermissionError(
                "Write permit refused: step parameters changed after approval "
                "(operation fingerprint mismatch)"
            )
        s = self._settings
        binding = issue_write_permit(
            token=secrets.token_hex(16),
            operation_fingerprint=live_fingerprint,
            adapter=intent.adapter.value,
            tenant_id=s.bc_tenant_id,
            environment_id=s.bc_environment_id,
            company_id=s.bc_company_id,
        )
        try:
            with mutating_permit(binding):
                yield
        except WriteTransportError as exc:
            if may_auto_release(exc.kind):
                self._approvals.release_write_after_clear_failure(intent.plan, intent.step)
            else:
                self._approvals.leave_in_flight_uncertain(intent.plan, intent.step)
            raise
        except PermissionError:
            # Pre-flight / permit rejection after begin — request never sent
            self._approvals.release_write_after_clear_failure(intent.plan, intent.step)
            raise
        except Exception:
            # Any other exception (ValueError, RuntimeError, timeout text, etc.)
            # is treated as REQUEST_SENT_OUTCOME_UNKNOWN — leave IN_FLIGHT.
            self._approvals.leave_in_flight_uncertain(intent.plan, intent.step)
            raise
        else:
            self._approvals.complete_write(intent.plan, intent.step)

    def revalidate_playwright_company(self, page_url: str) -> None:
        self._env.assert_playwright_company(page_url)

    def _assert_bc_api_target(self, intent: WriteIntent) -> None:
        path = str(intent.params.get("path") or intent.params.get("resource") or "")
        if path.startswith("http://") or path.startswith("https://"):
            raise PermissionError(
                "Scenario absolute URLs are rejected — BC API calls must use the configured target"
            )
        for forbidden in ("tenant_id", "environment_id", "company_id", "base_url"):
            if forbidden in intent.params:
                raise PermissionError(
                    f"Scenario parameter '{forbidden}' cannot override the configured BC target"
                )
        if intent.request_url:
            self._assert_request_url_safe(intent.request_url, allow_relative=False)
            self._assert_url_matches_configured_target(intent.request_url)

    def _assert_al_target(self, intent: WriteIntent) -> None:
        endpoint = intent.al_endpoint or intent.params.get("endpoint")
        if not endpoint:
            return
        self._env.assert_al_endpoint_allowed(str(endpoint))

    def _assert_playwright_target(self, intent: WriteIntent) -> None:
        page_url = intent.playwright_page_url or str(intent.params.get("url") or "")
        if not page_url:
            page_url = self._settings.bc_web_client_url
        if not page_url:
            raise PermissionError("Playwright write blocked: no page URL available for company validation")
        self._env.assert_playwright_company(page_url)

    def _assert_request_url_safe(self, url: str, *, allow_relative: bool) -> None:
        if url.startswith("http://") or url.startswith("https://"):
            self._env.assert_api_host_allowed(url)
            return
        if allow_relative:
            return
        raise PermissionError(f"BC API request URL must be absolute against an allowlisted host: {url}")

    def _assert_url_matches_configured_target(self, url: str) -> None:
        parsed = urlparse(url)
        path = parsed.path or ""
        s = self._settings
        if s.bc_tenant_id and s.bc_tenant_id not in path:
            raise PermissionError("API URL tenant segment does not match configured BC_TENANT_ID")
        if s.bc_environment_id and s.bc_environment_id not in path:
            raise PermissionError(
                "API URL environment segment does not match configured BC_ENVIRONMENT_ID"
            )
        if s.bc_company_id and f"companies({s.bc_company_id})" not in path:
            if s.bc_company_id not in path:
                raise PermissionError("API URL company segment does not match configured BC_COMPANY_ID")


# Re-export for adapters that classify transport outcomes
__all_failure_kinds__ = (WriteFailureKind, WriteTransportError, may_auto_release)
