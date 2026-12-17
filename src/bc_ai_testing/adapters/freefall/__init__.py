"""Read-only Freefall MCP adapter (engine ``computer_use``). See docs/FREEFALL_INTEGRATION.md."""

from bc_ai_testing.adapters.freefall.adapter import CU_READONLY_ACTIONS, FreefallAdapter
from bc_ai_testing.adapters.freefall.client import FreefallClient

__all__ = ["CU_READONLY_ACTIONS", "FreefallAdapter", "FreefallClient"]
