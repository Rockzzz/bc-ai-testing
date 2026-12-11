"""Adapter that maps plan steps onto Business Central API calls."""

from __future__ import annotations

from typing import Any

from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter
from bc_ai_testing.adapters.bc_api.client import BusinessCentralClient
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, OperationKind


class BcApiAdapter(BaseAdapter):
    adapter_type = AdapterType.BC_API

    def __init__(self, client: BusinessCentralClient | None = None) -> None:
        self._client = client or BusinessCentralClient()

    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        params = self.resolve_params(step, context)
        try:
            output = await self._dispatch(step.operation, params)
            # Promote configured output keys into shared context
            save_as = params.get("save_as")
            if isinstance(save_as, str) and save_as:
                context.variables[save_as] = output
            context.last_output = output
            return AdapterResult(success=True, output=output)
        except Exception as exc:  # noqa: BLE001 - surface adapter errors to engine
            return AdapterResult(success=False, error=str(exc))

    async def _dispatch(self, operation: OperationKind, params: dict[str, Any]) -> dict[str, Any]:
        path = str(params.get("path") or params.get("resource") or "")
        if not path and operation not in {OperationKind.DISCOVER, OperationKind.REPORT}:
            raise ValueError("bc_api steps require a 'path' or 'resource' parameter")

        query = params.get("query") if isinstance(params.get("query"), dict) else None
        body = params.get("body") if isinstance(params.get("body"), dict) else None

        if operation in {OperationKind.READ, OperationKind.QUERY, OperationKind.VERIFY}:
            return await self._client.get(path, params=query)
        if operation == OperationKind.CREATE:
            return await self._client.post(path, json_body=body)
        if operation == OperationKind.UPDATE:
            return await self._client.patch(path, json_body=body)
        if operation == OperationKind.DELETE:
            return await self._client.delete(path)
        if operation in {
            OperationKind.POST,
            OperationKind.RELEASE,
            OperationKind.SHIP,
            OperationKind.INVOICE,
            OperationKind.RECEIVE,
            OperationKind.CUSTOM,
        }:
            action = params.get("action")
            action_path = f"{path}/{action}" if action else path
            return await self._client.post(action_path, json_body=body)
        if operation == OperationKind.DISCOVER:
            # Generic entity discovery via OData metadata or listed resource
            discover_path = path or "$metadata"
            return await self._client.get(discover_path)
        raise ValueError(f"Unsupported bc_api operation: {operation}")
