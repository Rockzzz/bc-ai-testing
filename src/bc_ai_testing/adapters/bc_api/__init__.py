"""Business Central OData / REST API adapter."""

from bc_ai_testing.adapters.bc_api.client import BusinessCentralClient
from bc_ai_testing.adapters.bc_api.adapter import BcApiAdapter

__all__ = ["BcApiAdapter", "BusinessCentralClient"]
