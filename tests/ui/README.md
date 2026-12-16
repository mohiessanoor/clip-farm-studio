# tests/ui

Desktop and search-bar proofs. Production code: [`../../ui/`](../../ui/README.md).

| File | Door |
| --- | --- |
| `test_window.py` | pywebview target is loopback HTTP. |
| `test_openclaw.py` | LINK, FILE, WATCH, QUERY via `resolve_operator_intent`. Confirm gates. No fifth intent. |
| `test_openclaw_mcp.py` | QUERY may consult MCP. MCP cannot publish, upload, sync, admit, or confirm. |
| `test_boundaries.py` | `ui` does not call `load_env` or read ambient secrets. |
