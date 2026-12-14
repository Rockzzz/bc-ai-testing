# Desktop approval UI (future)

This folder is reserved for a **PySide6** desktop application that will:

- Show pending approval requests from the local SQLite store / MCP session
- Let a human approve or reject mutating Business Central operations
- Display risk level, step parameters, and linked test plan context

Install optional desktop dependencies:

```bash
pip install 'bc-ai-testing[desktop]'
```

Implementation is intentionally deferred. Pending approvals are listed by the CLI
and by `list_pending_approvals`. A human decides in an interactive CLI session.
MCP `decide_approval` always refuses and cannot record that decision.
