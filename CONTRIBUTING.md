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
4. For BC web client steps use the `bc_*` actions; see `knowledge/bc-ui-playbook.md` §7 and
   copy `scenarios/purchase/delivery_batch_adv100_value_change.yaml`.
5. Run `bc-ai-testing scenarios reload` / `pytest`.

## Recording BC UI lessons

Any quirk that cost a retry (missed click, hidden menu, unexpected dialog) gets a row in
`knowledge/bc-lessons.md` in the same change. New pages go in `src/bc_ai_testing/bc_ui/pages.yaml`.

## Adding an MCP tool

Register the tool in `src/bc_ai_testing/mcp_server/tools/registry.py` and document it in the README table.

## Tests

```powershell
pytest -q
```
