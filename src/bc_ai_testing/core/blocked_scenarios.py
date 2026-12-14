"""Scenarios that must not be executed.

Delivery Batch YAML does not match the Playwright action schema, and
``purchase.delivery_batch.db_f_inspect`` names purchase order 26KPO0491.
Those files stay loadable as historical data. The engine refuses them
before any browser or Business Central call.
"""

from __future__ import annotations

BLOCKED_SCENARIO_IDS = frozenset(
    {
        "purchase.delivery_batch.db_a01",
        "purchase.delivery_batch.db_f_inspect",
    }
)

BLOCKED_SCENARIO_REASON = (
    "This scenario is historical and is not an execution target. "
    "It is refused before a browser or Business Central call."
)
