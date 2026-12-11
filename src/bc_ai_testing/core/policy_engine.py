"""Policy decisions for approvals and risk classification."""

from __future__ import annotations

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.models.scenario import OperationKind

READONLY_OPS = {
    OperationKind.READ,
    OperationKind.QUERY,
    OperationKind.DISCOVER,
    OperationKind.VERIFY,
    OperationKind.REPORT,
}

HIGH_RISK_OPS = {
    OperationKind.DELETE,
    OperationKind.POST,
    OperationKind.INVOICE,
}


class PolicyEngine:
    """Determines whether an operation may auto-approve and its risk level."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def is_readonly(self, operation: OperationKind) -> bool:
        return operation in READONLY_OPS

    def requires_approval(self, operation: OperationKind, explicit: bool | None = None) -> bool:
        if explicit is not None:
            return explicit
        mode = self._settings.approval_mode
        if mode == "auto_all":
            return False
        if mode == "auto_readonly" and self.is_readonly(operation):
            return False
        return not self.is_readonly(operation) or mode == "require"

    def risk_level(self, operation: OperationKind) -> str:
        if operation in HIGH_RISK_OPS:
            return "high"
        if self.is_readonly(operation):
            return "low"
        return "medium"

    def may_auto_approve(self, operation: OperationKind) -> bool:
        mode = self._settings.approval_mode
        if mode == "auto_all":
            return True
        if mode == "auto_readonly" and self.is_readonly(operation):
            return True
        return False
