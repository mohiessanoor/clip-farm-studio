# cadence

Stage 6.5. One tick of the RackNerd host crontab. Not a loop inside the upload worker.

`python -m cadence once` scans `MEDIA_ROOT` for `clip_NNN.mp4` plus `listing.json`, reads that job's upload rows from the till, picks one eligible clip, and POSTs `POST /jobs/{id}/clips/{clipId}/upload`. The count of posts per day lives in the crontab (`--daily-cap`), not in a Python constant.

This module does not load `.env`. It talks to a till that is already up. The example crontab is [`../ops/racknerd/cadence/`](../ops/racknerd/cadence/README.md).

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/cadence/`](../tests/cadence/README.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Package marker. |
| `scan.py` | Find listed mp4s and recover `job_id` / `clip_id` from the tray path. |
| `pick.py` | Choose one clip that may be posted. |
| `request.py` | GET the job's uploads, then POST the existing door. |
| `__main__.py` | CLI: `--platform`, `--base-url`, `--media-root`, `--daily-cap`. |
