# Desktop approval UI (future)

This folder is reserved for a **PySide6** desktop application that will:

- Show pending approval requests from the local SQLite store / MCP session
- Let a human approve or reject mutating Business Central operations
- Display risk level, step parameters, and linked test plan context

Install optional desktop dependencies:

```bash
pip install 'bc-ai-testing[desktop]'
```

Implementation is intentionally deferred; the approval workflow is already
available via MCP tools (`list_pending_approvals`, `decide_approval`) and the CLI.
