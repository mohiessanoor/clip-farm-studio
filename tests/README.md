# tests

Proofs for the studio. From the repo root: `python -m pytest tests -q`. GitHub Actions runs that against empty Postgres and Redis (`.github/workflows/clip-farm.yml`). A cook with ffmpeg and provider keys is a local proof, not this workflow.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md).

| Folder | Proves |
| --- | --- |
| [`domain/`](domain/README.md) | Type legality: job, source, clip, signal, shelf, library, cost. |
| [`workshop/`](workshop/README.md) | Each cook step, the vision POST gate, and the gateway boundary. |
| [`door/`](door/README.md) | Till routes, admission, SSE, upload POST, search bar, worker wiring. |
| [`rail/`](rail/README.md) | Filing a ticket. Worker and sweep proofs also sit in `door/`. |
| [`ledger/`](ledger/README.md) | Tables, decisions, candidates, cost rows, trigram search. |
| [`discovery/`](discovery/README.md) | Lists, taste, seats, the look, admission boundaries. |
| [`config/`](config/README.md) | Credential pop, empty-object refusal, repr hiding secrets. |
| [`listing/`](listing/README.md) | `listing.json` shape and the allowlist. |
| [`sync/`](sync/README.md) | rsync plan, scrubbed env, laptop cleanup. |
| [`upload/`](upload/README.md) | A missing listing refuses the post. |
| [`cadence/`](cadence/README.md) | Scan, pick, POST, crontab shape. |
| [`ui/`](ui/README.md) | Loopback window, OpenClaw intents, MCP consult limits. |
| [`operator_mcp/`](operator_mcp/README.md) | Tool list is reads. Forbidden names stay refused. |
| [`eval/`](eval/README.md) | Fixture catalog, telemetry ingest, harness boundaries. |
| [`racknerd/`](racknerd/README.md) | `ops/racknerd/` layout: one host Postgres, one host Redis, Docker till and upload worker. |
| [`corpus/`](corpus/README.md) | Deterministic JSON replay. Expected files are hand-written. |
| `query/` | Package marker only. Query behaviour is proved under `operator_mcp/` and `ledger/`. |

`traceability.yml` maps FR/INV/IMP ids to pytest node ids. `test_traceability.py` fails when that map and the suite drift apart. The corpus does not change production behaviour and is not the Stage 7 eval harness.
