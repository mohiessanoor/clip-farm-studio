# tests/operator_mcp

Read-only tool proofs. Production code: [`../../operator_mcp/`](../../operator_mcp/README.md).

| File | Door |
| --- | --- |
| `test_tools.py` | Each allowed tool returns a structured read. |
| `test_boundaries.py` | No writes in the SQL. Query and MCP do not import the cook or a ledger writer. Core packages do not import `operator_mcp`. The tool list is the allowed inspect set. |
