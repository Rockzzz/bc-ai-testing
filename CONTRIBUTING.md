# Contributing

## Principles

- Keep the framework **area-agnostic** — do not hard-code procurement-only flows.
- Every mutating Business Central operation must go through the **approval** gate.
- Prefer small, composable adapters and Pydantic models over large monoliths.
- Never commit secrets, `.env` files, or SQLite runtime databases.

## Adding a scenario

1. Create `scenarios/<area>/your_scenario.yaml`.
2. Follow the `ScenarioDefinition` schema (`id`, `name`, `description`, `area`, `steps`).
3. Mark mutating steps with `requires_approval: true`.
4. Run `bc-ai-testing scenarios reload` / `pytest`.

## Adding an MCP tool

Register the tool in `src/bc_ai_testing/mcp_server/tools/registry.py` and document it in the README table.

## Tests

```powershell
pytest -q
```
