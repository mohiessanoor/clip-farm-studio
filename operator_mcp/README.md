# operator_mcp

Operator-only, read-only MCP. `python -m operator_mcp` speaks stdio JSON-RPC. Tools call `query/`. They do not subscribe to Redis, run the eval harness, or start a cook.

`__main__` is the composition root: it reads `DATABASE_URL` once and calls `serve(database_url=...)`. `server.py` does not read the process environment.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/operator_mcp/`](../tests/operator_mcp/README.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Package marker. |
| `__main__.py` | Process entry. Loads `DATABASE_URL`, starts `serve`. |
| `server.py` | JSON-RPC surface. Requires `database_url`; no ambient env. |
| `tools.py` | The tool list and the handlers. |

Allowed tools: `ledger.search`, `job.status`, `job.search`, `candidate.search`, `decision.search`, `shelf.list`, `upload.history`, `upload.search`, `cost.search`, `cost.summarize`, `harness.report`.

Refused names: `publish`, `upload`, `delete`, `sync`, `approve`, `confirm`, `admit`, `execute`.
