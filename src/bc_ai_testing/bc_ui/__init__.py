"""Business Central web-client UI layer: shared JS helper, Playwright client, bc_* actions.

Start with knowledge/bc-ui-playbook.md. Entry points:
    BCPage          - Playwright wrapper (open by URL, read grids/fields, set cells, dialogs)
    run_bc_action   - executes one YAML bc_* action
    helpers_js_min  - the JS helper for agents that drive a browser tool directly
"""

from bc_ai_testing.bc_ui.actions import (
    BC_ACTIONS,
    BC_MUTATING_ACTIONS,
    BC_READONLY_ACTIONS,
    run_bc_action,
    values_match,
)
from bc_ai_testing.bc_ui.client import BCPage, BCUIError
from bc_ai_testing.bc_ui.js import helpers_js, helpers_js_min
from bc_ai_testing.bc_ui.urls import bc_filter, page_url

__all__ = [
    "BC_ACTIONS",
    "BC_MUTATING_ACTIONS",
    "BC_READONLY_ACTIONS",
    "BCPage",
    "BCUIError",
    "bc_filter",
    "helpers_js",
    "helpers_js_min",
    "page_url",
    "run_bc_action",
    "values_match",
]
