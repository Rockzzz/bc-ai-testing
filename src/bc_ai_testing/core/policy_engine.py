"""Policy decisions for approvals, mutation classification, and risk."""

from __future__ import annotations

from enum import StrEnum

from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.models.scenario import OperationKind


class OperationRisk(StrEnum):
    """How a Business Central operation is allowed to run.

    The classes are separate. A state change is not a release, and a release
    is not a financial or inventory post. Each class has its own gate.
    """

    READONLY = "readonly"
    STATE_CHANGE = "state_change"
    IRREVERSIBLE = "irreversible"
    DESTRUCTIVE = "destructive"
    POSTING = "posting"


READONLY_OPS = frozenset(
    {
        OperationKind.READ,
        OperationKind.QUERY,
        OperationKind.DISCOVER,
        OperationKind.VERIFY,
        OperationKind.REPORT,
    }
)

# Changes business data and can be corrected by a later business action.
STATE_CHANGE_OPS = frozenset(
    {
        OperationKind.CREATE,
        OperationKind.UPDATE,
        OperationKind.CUSTOM,
        OperationKind.UI_ACTION,
    }
)

# Difficult or impossible to reverse. Release is not a ledger post.
IRREVERSIBLE_OPS = frozenset({OperationKind.RELEASE})

# Deletes a record. Not a financial post and not a Release.
DESTRUCTIVE_OPS = frozenset({OperationKind.DELETE})

# Posts financial or inventory transactions.
POSTING_OPS = frozenset(
    {
        OperationKind.POST,
        OperationKind.INVOICE,
        OperationKind.RECEIVE,
        OperationKind.SHIP,
    }
)

# UI actions that cannot change BC data
READONLY_UI_ACTION_TYPES = frozenset(
    {
        "screenshot",
        "wait_for",
        "expect_text",
        "wait",
        # bc_* read-only actions (bc_ai_testing.bc_ui.actions.BC_READONLY_ACTIONS).
        # Kept literal here so policy does not import the UI layer; a unit test keeps
        # the two lists equal.
        "bc_open",
        "bc_page_info",
        "bc_read_grid",
        "bc_read_fields",
        "bc_expect_dialog",
        "bc_screenshot",
        "bc_expand",
        "bc_select_row",
        "bc_read_fasttabs",
        # computer_use read-only actions (bc_ai_testing.adapters.freefall.CU_READONLY_ACTIONS).
        # Observation and model questions only; a unit test keeps the two lists equal.
        "cu_observe",
        "cu_window_title",
        "cu_open_url",
        "cu_expect",
        "cu_identify_page",
        "cu_expect_no_dialog",
        "cu_read_value",
        "cu_read_page",
    }
)


class PolicyEngine:
    """Determines mutation class, approval need, and risk level.

    YAML ``requires_approval: false`` is ignored for mutating operations (fail closed).
    """

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def is_readonly(self, operation: OperationKind) -> bool:
        return operation in READONLY_OPS

    def is_mutating(self, operation: OperationKind) -> bool:
        return not self.is_readonly(operation)

    def operation_risk(
        self, operation: OperationKind, params: dict | None = None
    ) -> OperationRisk:
        """Classify an operation. Unknown mutating work is a state change."""
        if operation in READONLY_OPS:
            return OperationRisk.READONLY
        if operation in DESTRUCTIVE_OPS:
            return OperationRisk.DESTRUCTIVE
        if operation in POSTING_OPS:
            return OperationRisk.POSTING
        if operation in IRREVERSIBLE_OPS:
            return OperationRisk.IRREVERSIBLE
        if operation == OperationKind.UI_ACTION and params is not None and "actions" in params:
            actions = params.get("actions")
            if not self.playwright_actions_mutating(actions if isinstance(actions, list) else None):
                return OperationRisk.READONLY
        if operation in STATE_CHANGE_OPS or self.is_mutating(operation):
            return OperationRisk.STATE_CHANGE
        return OperationRisk.STATE_CHANGE

    def is_posting(self, operation: OperationKind) -> bool:
        return operation in POSTING_OPS

    def is_destructive(self, operation: OperationKind) -> bool:
        return operation in DESTRUCTIVE_OPS

    def is_irreversible(self, operation: OperationKind) -> bool:
        return operation in IRREVERSIBLE_OPS

    def is_posting_or_irreversible(self, operation: OperationKind) -> bool:
        """True for a closed class. The classes do not share a switch."""
        return (
            self.is_posting(operation)
            or self.is_irreversible(operation)
            or self.is_destructive(operation)
        )

    def playwright_actions_mutating(self, actions: list | None) -> bool:
        if not actions:
            return True  # fail closed: unknown UI work is treated as mutating
        for action in actions:
            if not isinstance(action, dict):
                return True
            kind = str(action.get("type", "")).lower()
            if kind not in READONLY_UI_ACTION_TYPES:
                return True
        return False

    def step_is_mutating(self, operation: OperationKind, params: dict | None = None) -> bool:
        params = params or {}
        if operation == OperationKind.UI_ACTION:
            actions = params.get("actions") if isinstance(params.get("actions"), list) else None
            return self.playwright_actions_mutating(actions)
        return self.is_mutating(operation)

    def requires_approval(self, operation: OperationKind, explicit: bool | None = None) -> bool:
        """Approval requirement for a step.

        For mutating ops, ``explicit=False`` from YAML is ignored.
        Readonly ops honour explicit flags and approval_mode.
        """
        if self.is_mutating(operation):
            # Mutating operations always require human approval (P0)
            return True

        if explicit is not None:
            return explicit

        mode = self._settings.approval_mode
        if mode in {"auto_all", "auto_readonly"}:
            return False
        return mode == "require"

    def risk_level(self, operation: OperationKind, params: dict | None = None) -> str:
        risk = self.operation_risk(operation, params)
        if risk == OperationRisk.POSTING or risk == OperationRisk.DESTRUCTIVE:
            return "critical"
        if risk == OperationRisk.IRREVERSIBLE:
            return "high"
        if risk == OperationRisk.READONLY:
            return "low"
        return "medium"

    def may_auto_approve(self, operation: OperationKind) -> bool:
        """Auto-approve is never allowed for mutating operations."""
        if self.is_mutating(operation):
            return False
        mode = self._settings.approval_mode
        if mode == "auto_all":
            return True
        if mode == "auto_readonly" and self.is_readonly(operation):
            return True
        return False
