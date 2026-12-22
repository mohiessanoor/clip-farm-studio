# handoff

Composition root for the laptop cook-done chain. Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: `../tests/handoff/`.

| File | Owns |
| --- | --- |
| `__main__.py` | `python -m handoff once`. Loads env here. Exit 1 when a step failed. |
| `run.py` | `run_once()`: sweep, arrange shelf, place, listings, rsync, VPS ledger mirror, optional cadence SSH. |
| `vps_mirror.py` | Upsert `COMPLETED` jobs on `clipfarm_misc` with clip paths under `MEDIA_ROOT`; optional `cadence once` over SSH. |

The cook worker calls `run_once()` after a job is `COMPLETED`; a failure is logged and never fails the job. `ops/desktop/watch-autonomous.ps1` runs it again as catch-up.

Env: `STUDIO_CHANNEL`, `CLIP_FARM_SYNC_REMOTE`, `CLIP_FARM_VPS_DATABASE_URL` (misc Postgres reachable from the laptop), `CLIP_FARM_SYNC_MEDIA_ROOT` (optional override, else parsed from the rsync path), optional local Qwen. Optional cadence: `CLIP_FARM_CADENCE_AFTER_SYNC=1`, `CLIP_FARM_CADENCE_SSH_HOST`, `CLIP_FARM_CADENCE_BASE_URL`, `CLIP_FARM_CADENCE_MEDIA_ROOT`. Publish clips already synced are remembered in `clips/handoff-synced.txt`. Sync fails fast on a dropped connection. No `aigateway` import and no direct upload publishers.
