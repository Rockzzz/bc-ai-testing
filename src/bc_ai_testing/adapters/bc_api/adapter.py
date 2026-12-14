"""Adapter that maps plan steps onto Business Central API calls."""

from __future__ import annotations

from typing import Any

from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter
from bc_ai_testing.adapters.bc_api.client import BusinessCentralClient
from bc_ai_testing.core.safety_gate import SafetyGate
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType, OperationKind


class BcApiAdapter(BaseAdapter):
    adapter_type = AdapterType.BC_API

    def __init__(
        self,
        client: BusinessCentralClient | None = None,
        safety_gate: SafetyGate | None = None,
    ) -> None:
        super().__init__(safety_gate=safety_gate)
        self._client = client or BusinessCentralClient()

    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        params = self.resolve_params(step, context)
        path = str(params.get("path") or params.get("resource") or "")
        request_url: str | None = None
        if path and not (path.startswith("http://") or path.startswith("https://")):
            try:
                request_url = self._client.resolve_url(path if path else "$metadata")
            except PermissionError:
                request_url = path
        else:
            request_url = path or None

        intent = self._build_intent(step, context, params, request_url=request_url)
        try:
            async with self._write_session(intent):
                from bc_ai_testing.core.write_permit import current_mutating_permit

                binding = current_mutating_permit()
                if binding is not None:
                    self._client.bind_operation_fingerprint(binding.operation_fingerprint)
                try:
                    output = await self._dispatch(step.operation, params)
                finally:
                    self._client.bind_operation_fingerprint(None)
        except PermissionError as exc:
            return AdapterResult(success=False, error=str(exc))
        except Exception as exc:  # noqa: BLE001
            return AdapterResult(success=False, error=str(exc))

        save_as = params.get("save_as")
        if isinstance(save_as, str) and save_as:
            context.variables[save_as] = output
        context.last_output = output
        return AdapterResult(success=True, output=output)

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
        if operation == OperationKind.CUSTOM:
            action = params.get("action")
            if not action:
                raise PermissionError(
                    "Unregistered CUSTOM operations are blocked — "
                    "provide an explicit 'action' bound to an approved step"
                )
            return await self._client.post(f"{path}/{action}", json_body=body)
        if operation in {
            OperationKind.POST,
            OperationKind.RELEASE,
            OperationKind.SHIP,
            OperationKind.INVOICE,
            OperationKind.RECEIVE,
        }:
            action = params.get("action")
            action_path = f"{path}/{action}" if action else path
            return await self._client.post(action_path, json_body=body)
        if operation == OperationKind.DISCOVER:
            discover_path = path or "$metadata"
            return await self._client.get(discover_path)
        raise ValueError(f"Unsupported bc_api operation: {operation}")
