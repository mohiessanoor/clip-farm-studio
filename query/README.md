# query

Read models for the operator. Structured records. They call `ledger/inspect.py` and do not write the book, admit a candidate, publish a shelf, or price a call.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). The MCP names in front of these models are [`../operator_mcp/`](../operator_mcp/README.md). Proofs live with those tools and with `tests/ledger/`, not in a `tests/query/` suite.

| File | Owns |
| --- | --- |
| `__init__.py` | Re-exports the read functions. |
| `ledger.py` | Search jobs, decisions, uploads, or clips. |
| `jobs.py` | Status and fuzzy search. Status comes from Postgres, not Redis. |
| `candidates.py` | Explain a candidate's state. Does not admit. |
| `shelf.py` | Current shelf ranking from ledger facts. Does not publish. |
| `uploads.py` | Upload history. The clock is `jobs.updated_at`. |
| `cost.py` | Cost search and summary. Does not cook or reprice. |
| `eval_reports.py` | Stored harness JSON. Does not run the harness. |
