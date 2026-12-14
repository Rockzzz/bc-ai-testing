# MCP client setup

## Prerequisites

```powershell
cd "D:\AL development\bc-ai-testing"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
bc-ai-testing secrets set bc-client-secret
```

## Claude Desktop

Merge `config/mcp.claude-desktop.json` into:

`%APPDATA%\Claude\claude_desktop_config.json`

Update tenant, environment, company, client id, and paths.

## Cursor

Add the server from `config/mcp.cursor.json` to your Cursor MCP settings.
Prefer the project venv Python:

```json
"command": "D:/AL development/bc-ai-testing/.venv/Scripts/python.exe",
"args": ["-m", "bc_ai_testing.mcp_server.server"]
```

## Suggested AI workflow

1. `discover_tests_from_request` or `list_test_scenarios`
2. `create_test_plan`
3. `submit_test_plan_for_approval`
4. Present pending approvals to the user. A human decides in an interactive CLI session (`bc-ai-testing approvals decide`). Do not call MCP `decide_approval`; it always refuses.
5. `execute_test_plan`
6. `get_test_run` and share report paths
