# ledger

Postgres. The book survives the process that wrote it. Redis is not this package.

The till inserts `PENDING` and does not set `PROCESSING`. The worker writes the rest. `inspect.py` is the only SELECT-only surface; operator MCP reads through it.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/ledger/`](../tests/ledger/README.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Re-exports the write and fetch functions the worker and the till use. |
| `jobs.py` | `jobs`, including coarse status and `current_step`. |
| `clips.py` | `generated_clips`. One row per artefact. |
| `signals.py` | `signals`. |
| `decisions.py` | `decisions`. |
| `uploads.py` | `uploads`. One row per clip per platform. |
| `candidates.py` | `discovery_candidates`. A row here is not a job. |
| `cost.py` | Cost ledger. Does not change jobs. |
| `eval_reports.py` | Stored eval harness output per fixture. |
| `inspect.py` | SELECT-only operator reads, including trigram search. |

Schema is created by these modules when a table is missing. RackNerd keeps one host Postgres; gaming, crypto, and misc are databases on it.
