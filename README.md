# BC AI Testing Framework

AI-accessible testing platform for **Microsoft Dynamics 365 Business Central** customizations.

MCP-compatible clients (Claude Desktop, Claude Code, Cursor, and other agents) can:

1. Accept **natural-language** testing requirements  
2. **Discover** scenario catalogs across all BC areas (sales, purchase, finance, inventory, warehouse, manufacturing, HR, custom, …)  
3. Generate structured **test plans**  
4. Request **human approval** for every data-changing operation  
5. **Execute** approved tests via BC API, AL Test bridge, or Playwright  
6. **Verify** results and produce Markdown/JSON **reports**

This repository is a **standalone product**. It is not part of BC Connect / BC-Proxy.

## Quick start

```powershell
cd "D:\AL development\bc-ai-testing"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# Store the BC app client secret in Windows Credential Manager
bc-ai-testing secrets set bc-client-secret

copy .env.example .env
# Edit .env with tenant, environment, company id, client id

bc-ai-testing scenarios list
bc-ai-testing plan create "Verify sales order release" --scenario-id sales.order.release
```

Start the MCP server:

```powershell
bc-ai-testing-mcp
# or
python -m bc_ai_testing.mcp_server.server
```

Client config samples: [`config/mcp.claude-desktop.json`](config/mcp.claude-desktop.json), [`config/mcp.cursor.json`](config/mcp.cursor.json).  
Setup guide: [`docs/mcp-setup.md`](docs/mcp-setup.md).  
Architecture: [`docs/architecture.md`](docs/architecture.md).

## Layout

```text
bc-ai-testing/
├── src/bc_ai_testing/
│   ├── mcp_server/          # MCP stdio server + tools
│   ├── core/                # orchestrator, approval, execution, verification, policy
│   ├── adapters/            # bc_api, al_test, playwright
│   ├── scenarios/           # registry + YAML/JSON loader
│   ├── storage/             # SQLite persistence
│   ├── reporting/           # Markdown/JSON reports
│   ├── secrets/             # Windows Credential Manager (keyring)
│   ├── config/              # settings
│   └── models/              # Pydantic models
├── scenarios/               # Bundled multi-area scenario definitions
├── config/                  # default.yaml + MCP client snippets
├── desktop/                 # Future PySide6 approval UI
├── tests/                   # pytest
└── docs/
```

## MCP tools

| Tool | Purpose |
| --- | --- |
| `list_test_scenarios` | Browse/filter scenario catalog |
| `discover_tests_from_request` | NL → matching scenarios |
| `get_test_scenario` | Full scenario definition |
| `create_test_plan` | Build approvable plan |
| `submit_test_plan_for_approval` | Open approval requests |
| `list_pending_approvals` | Show approval requests. MCP `decide_approval` always refuses; a human uses the CLI |
| `execute_test_plan` | Run only after approvals |
| `get_test_run` / `list_test_runs` | History + verification |
| `reload_scenarios` | Hot-reload YAML/JSON |

## Approval policy

| Mode | Behavior |
| --- | --- |
| `require` (default) | Every step that policy marks as needing approval waits for a human |
| `auto_readonly` | Read/query/verify/discover may auto-approve; mutations still require approval |
| `auto_all` | Auto-approve everything — **sandbox only** |

## Optional extras

```powershell
pip install -e ".[playwright]"
playwright install chromium

pip install -e ".[desktop]"   # future PySide6 UI
pip install -e ".[api]"       # optional FastAPI companion service
pip install -e ".[all]"
```

## Development

```powershell
pytest
ruff check src tests
```

## License

MIT — see [LICENSE](LICENSE).
