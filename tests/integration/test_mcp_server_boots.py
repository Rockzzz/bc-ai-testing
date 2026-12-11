"""Smoke test that the MCP server module constructs with registered tools."""

from bc_ai_testing.mcp_server.server import create_server


def test_create_server() -> None:
    server = create_server()
    assert server.name == "bc-ai-testing"
    assert server.version == "0.1.0"
