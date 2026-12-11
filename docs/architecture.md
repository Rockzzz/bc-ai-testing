# Architecture

## Overview

`bc-ai-testing` is a standalone Python framework that exposes Business Central
customization testing to MCP-compatible AI clients. The AI proposes tests; humans
approve every data-changing operation; adapters execute against BC; verification
and reporting close the loop.

```text
AI Client (Claude / Cursor / …)
        │  MCP stdio
        ▼
┌───────────────────┐
│  MCP Server       │  discover / plan / approve / execute / report tools
└─────────┬─────────┘
          │
          ▼
┌───────────────────┐
│  TestOrchestrator │
│  ├ PolicyEngine   │
│  ├ ApprovalMgr    │
│  ├ ExecutionEngine│
│  └ Verification   │
└─────────┬─────────┘
          │
    ┌─────┴──────┬────────────┐
    ▼            ▼            ▼
 BC API      AL Test      Playwright
 Adapter     Adapter       Adapter
    │            │            │
    └─────┬──────┴────────────┘
          ▼
   SQLite history + Markdown/JSON reports
```

## Human-in-the-loop

1. `create_test_plan` builds structured steps from scenarios.
2. `submit_test_plan_for_approval` opens approval requests for mutating ops.
3. `decide_approval` records the human decision (CLI, MCP, or future PySide6 UI).
4. `execute_test_plan` refuses any step that still lacks approval.

Approval mode (`require` | `auto_readonly` | `auto_all`) is a policy setting.
`auto_all` is intended only for disposable sandboxes.

## Extensibility

| Extension point | How |
| --- | --- |
| New scenario | Add YAML/JSON under `scenarios/<area>/` |
| New adapter | Implement `BaseAdapter`, register in `ExecutionEngine` |
| New MCP tool | Register in `mcp_server/tools/registry.py` |
| Custom assertions | Extend `AssertionOperator` + `VerificationEngine` |

## Security

- Client secrets live in Windows Credential Manager via `keyring`.
- Mutating BC calls are blocked without approval.
- Prefer Sandbox environments for automated testing.
