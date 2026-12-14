"""Adapter for triggering AL test codeunits via an allowlisted HTTP bridge."""

from __future__ import annotations

from typing import Any

import httpx

from bc_ai_testing.adapters.al_test.response import interpret_al_bridge_payload
from bc_ai_testing.adapters.base import (
    AdapterContext,
    AdapterResult,
    BaseAdapter,
    ExecutionDisposition,
)
from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.core.safety_gate import SafetyGate
from bc_ai_testing.core.transport_classification import classify_transport_failure
from bc_ai_testing.core.write_failures import WriteFailureKind, WriteTransportError, may_auto_release
from bc_ai_testing.core.write_permit import require_write_permit
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType


class AlTestAdapter(BaseAdapter):
    adapter_type = AdapterType.AL_TEST

    def __init__(
        self,
        settings: Settings | None = None,
        endpoint: str | None = None,
        safety_gate: SafetyGate | None = None,
    ) -> None:
        super().__init__(safety_gate=safety_gate)
        self._settings = settings or get_settings()
        self._endpoint = endpoint

    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        params = self.resolve_params(step, context)
        codeunit = params.get("codeunit")
        method = params.get("method")
        if not codeunit:
            return AdapterResult(
                success=False,
                error="al_test steps require a 'codeunit' parameter",
            )

        raw_endpoint = self._endpoint or params.get("endpoint")
        endpoint = str(raw_endpoint).strip() if raw_endpoint else ""
        payload: dict[str, Any] = {
            "codeunit": codeunit,
            "method": method,
            "arguments": params.get("arguments", {}),
            "filter": params.get("filter"),
        }
        if not endpoint:
            output = {
                "execution": ExecutionDisposition.NOT_RUN.value,
                "executed": False,
                "reason": "endpoint_not_configured",
                "message": (
                    "AL test was not executed because no bridge endpoint is configured."
                ),
                "request": payload,
            }
            context.last_output = output
            return AdapterResult(
                success=False,
                output=output,
                error=output["message"],
                disposition=ExecutionDisposition.NOT_RUN,
            )

        intent = self._build_intent(
            step,
            context,
            params,
            al_endpoint=endpoint,
        )

        try:
            async with self._write_session(intent):
                # Enforce operation-bound permit before any outbound mutation
                from bc_ai_testing.core.write_permit import current_mutating_permit

                binding = current_mutating_permit()
                if binding is None:
                    raise PermissionError("AL Test mutation requires an active write permit")
                require_write_permit(
                    adapter=AdapterType.AL_TEST.value,
                    operation_fingerprint=binding.operation_fingerprint,
                    tenant_id=self._settings.bc_tenant_id,
                    environment_id=self._settings.bc_environment_id,
                    company_id=self._settings.bc_company_id,
                )

                data = await self._post_bridge(endpoint, payload)
                verdict = interpret_al_bridge_payload(data)
                output = {
                    "executed": verdict.executed,
                    "passed": verdict.passed,
                    "execution": (
                        ExecutionDisposition.EXECUTED.value
                        if verdict.executed
                        else ExecutionDisposition.NOT_RUN.value
                    ),
                    "ambiguous": False,
                }
                context.last_output = output
                if not verdict.executed:
                    return AdapterResult(
                        success=False,
                        output=output,
                        error="AL bridge reported that the test did not execute",
                        disposition=ExecutionDisposition.NOT_RUN,
                    )
                return AdapterResult(
                    success=verdict.passed,
                    output=output,
                    error=None if verdict.passed else "AL bridge reported that the test failed",
                    disposition=ExecutionDisposition.EXECUTED,
                )
        except WriteTransportError as exc:
            # The write session has already left an ambiguous send IN_FLIGHT
            # and has not released it. Do not retry.
            ambiguous = not may_auto_release(exc.kind)
            output = {
                "executed": False,
                "passed": False,
                "execution": "unknown" if ambiguous else "not_run",
                "ambiguous": ambiguous,
                "failure_kind": exc.kind.value,
            }
            context.last_output = output
            return AdapterResult(
                success=False,
                output=output,
                error=str(exc),
                disposition=(
                    ExecutionDisposition.EXECUTED
                    if ambiguous
                    else ExecutionDisposition.NOT_RUN
                ),
            )
        except PermissionError as exc:
            return AdapterResult(success=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001
            return AdapterResult(success=False, error=str(exc))

    async def _post_bridge(self, endpoint: str, payload: dict[str, Any]) -> Any:
        try:
            async with httpx.AsyncClient(timeout=120) as client:
                response = await client.post(endpoint, json=payload)
        except httpx.RequestError as exc:
            kind = classify_transport_failure(exc)
            if kind == WriteFailureKind.CONNECTION_NOT_ESTABLISHED:
                message = "AL bridge connection was not established"
            elif isinstance(exc, httpx.TimeoutException):
                message = "AL bridge timed out"
            else:
                message = "AL bridge request failed"
            raise WriteTransportError(kind, message) from exc
        if response.status_code >= 400:
            raise WriteTransportError(
                WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
                f"AL bridge HTTP {response.status_code}",
            )
        try:
            return response.json()
        except Exception as exc:
            raise WriteTransportError(
                WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
                "AL bridge response was not valid JSON",
            ) from exc
