# handoff

Composition root for the laptop cook-done chain. Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: `../tests/handoff/`.

| File | Owns |
| --- | --- |
| `__main__.py` | `python -m handoff once`. Loads env here. Exit 1 when a step failed. |
| `run.py` | `run_once()`: sweep, arrange shelf, place, write `listing.json` for the publish set, rsync. |

The cook worker calls `run_once()` after a job is `COMPLETED`; a failure is logged and never fails the job. `ops/desktop/watch-autonomous.ps1` runs it again as catch-up.

Reads `STUDIO_CHANNEL` (listing channel), `CLIP_FARM_SYNC_REMOTE` (rsync destination; unset skips sync with an error), and optional local Qwen (skipped when Ollama does not answer). Publish clips already synced are remembered in `clips/handoff-synced.txt` so a rerun does not send them twice. Sync fails fast on a dropped connection; the next run retries. No upload, cadence, or `aigateway`.
