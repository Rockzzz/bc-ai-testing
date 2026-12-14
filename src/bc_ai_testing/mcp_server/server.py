"""MCP stdio server entrypoint for AI clients (Claude Desktop, Cursor, etc.)."""

from __future__ import annotations

import logging
import sys
from typing import Any

from bc_ai_testing import __version__
from bc_ai_testing.config.settings import get_settings
from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.mcp_server.tools.registry import register_tools

logger = logging.getLogger("bc_ai_testing.mcp")


def _load_mcp_server_class() -> type[Any]:
    """Support both MCP Python SDK v1 (FastMCP) and v2 (MCPServer)."""
    try:
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ModuleNotFoundError:
        from mcp.server.fastmcp import FastMCP

        return FastMCP


def create_server() -> Any:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )

    orchestrator = TestOrchestrator(settings)
    server_cls = _load_mcp_server_class()
    # FastMCP(name=..., instructions=...); MCPServer accepts the same basics.
    try:
        mcp = server_cls(
            name="bc-ai-testing",
            instructions=(
                "AI-powered Business Central Testing Framework. "
                "Use discover/list tools to find scenarios, create_test_plan to build a plan, "
                "submit_test_plan_for_approval for human-in-the-loop authorization of "
                "data-changing operations, then execute_test_plan and inspect runs/reports. "
                "Never execute mutating steps without interactive human approval. "
                "MCP agents cannot approve writes or access the approval gate secret."
            ),
        )
    except TypeError:
        mcp = server_cls("bc-ai-testing")

    # FastMCP has no built-in version attribute; expose for smoke tests / clients.
    if not hasattr(mcp, "version"):
        try:
            object.__setattr__(mcp, "version", __version__)
        except Exception:  # noqa: BLE001
            mcp.version = __version__  # type: ignore[attr-defined]

    register_tools(mcp, orchestrator)
    logger.info("bc-ai-testing MCP server v%s ready", __version__)
    return mcp


def main() -> None:
    """CLI entrypoint: ``bc-ai-testing-mcp``."""
    server = create_server()
    if hasattr(server, "run"):
        try:
            server.run(transport="stdio")
        except TypeError:
            server.run()
    else:  # pragma: no cover
        raise RuntimeError("MCP server object has no run() method")


if __name__ == "__main__":
    main()
