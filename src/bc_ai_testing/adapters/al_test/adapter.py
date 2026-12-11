"""Adapter for triggering AL test codeunits via BC API / test endpoints.

This adapter is intentionally conservative: it records intent and can call a
configured HTTP endpoint that wraps the AL Test Tool. Direct in-process AL
execution is not possible from Python.
"""

from __future__ import annotations

from typing import Any

import httpx

from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter
from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType


class AlTestAdapter(BaseAdapter):
    adapter_type = AdapterType.AL_TEST

    def __init__(
        self,
        settings: Settings | None = None,
        endpoint: str | None = None,
    ) -> None:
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

        payload: dict[str, Any] = {
            "codeunit": codeunit,
            "method": method,
            "arguments": params.get("arguments", {}),
            "filter": params.get("filter"),
        }

        endpoint = self._endpoint or params.get("endpoint")
        if not endpoint:
            # Dry-run / planning mode when no AL test bridge is configured
            output = {
                "mode": "planned",
                "message": (
                    "AL Test Tool bridge endpoint not configured; "
                    "step recorded for execution once a bridge is available."
                ),
                "request": payload,
            }
            context.last_output = output
            return AdapterResult(success=True, output=output)

        try:
            async with httpx.AsyncClient(timeout=120) as client:
                response = await client.post(str(endpoint), json=payload)
                response.raise_for_status()
                data = response.json()
            context.last_output = data
            passed = bool(data.get("passed", data.get("success", False)))
            return AdapterResult(success=passed, output=data, error=None if passed else str(data))
        except Exception as exc:  # noqa: BLE001
            return AdapterResult(success=False, error=str(exc))
