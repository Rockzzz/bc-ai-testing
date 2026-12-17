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
│   ├── bc_ui/               # BC web client kit: __bc JS helper, Playwright BCPage, bc_* actions
│   ├── scenarios/           # registry + YAML/JSON loader
│   ├── storage/             # SQLite persistence
│   ├── reporting/           # Markdown/JSON reports
│   ├── secrets/             # Windows Credential Manager (keyring)
│   ├── config/              # settings
│   └── models/              # Pydantic models
├── scenarios/               # Bundled multi-area scenario definitions
├── knowledge/               # BC UI playbook, lessons log, sandbox test data (read before UI work)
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

## Testing through the BC web client

Agents start at [AGENTS.md](AGENTS.md). The kit has three parts:

- **`knowledge/`**: how to drive BC ([playbook](knowledge/bc-ui-playbook.md)), a log of
  every quirk that cost a retry ([lessons](knowledge/bc-lessons.md)), and known sandbox records.
- **`window.__bc`**: one JavaScript helper that reads BC grids, fields, dialogs and errors
  as small JSON. Any browser tool can use it: `bc-ai-testing ui js` prints it for pasting.
  Playwright injects it automatically.
- **`bc_*` scenario actions**: Playwright steps written as data, for example:

```yaml
- {type: bc_open, page: payment_stages, filter: {Document No.: 26KPO0505}}
- {type: bc_read_grid, cols: [Batch No., Paid Amount, Status],
   expect: [{where: {Batch No.: 2}, values: {Status: Fully Paid}}]}
- {type: bc_set_cell, grid: Lines, key: {Line No.: 20000}, column: Direct Unit Cost Excl. VAT, value: 20}
```

```powershell
bc-ai-testing ui login                                  # sign in once, saves data/.auth state
bc-ai-testing ui url purchase_order -f "No.=26KPO0505"  # filtered page URL
bc-ai-testing ui pages                                  # page aliases
```

Read-only `bc_*` actions run without approval. Changes need approval and a write
permit. Posting also needs `TEST_ALLOW_POSTING=true`.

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
