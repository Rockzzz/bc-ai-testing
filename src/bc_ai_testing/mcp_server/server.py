"""MCP stdio server entrypoint for AI clients (Claude Desktop, Cursor, etc.)."""

from __future__ import annotations

import logging
import sys

from mcp.server.mcpserver import MCPServer

from bc_ai_testing import __version__
from bc_ai_testing.config.settings import get_settings
from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.mcp_server.tools.registry import register_tools

logger = logging.getLogger("bc_ai_testing.mcp")


def create_server() -> MCPServer:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )

    orchestrator = TestOrchestrator(settings)
    mcp = MCPServer(
        name="bc-ai-testing",
        version=__version__,
        instructions=(
            "AI-powered Business Central Testing Framework. "
            "Use discover/list tools to find scenarios, create_test_plan to build a plan, "
            "submit_test_plan_for_approval and decide_approval for human-in-the-loop "
            "authorization of data-changing operations, then execute_test_plan and "
            "inspect runs/reports. Never execute mutating steps without approval."
        ),
    )
    register_tools(mcp, orchestrator)
    logger.info("bc-ai-testing MCP server v%s ready", __version__)
    return mcp


def main() -> None:
    """CLI entrypoint: ``bc-ai-testing-mcp``."""
    server = create_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
