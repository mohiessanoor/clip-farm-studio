# RackNerd layout (Stage 6 proof 3)

This box is the 4 vCPU / 4 GB VPS. Isolation is tenancy (named databases and Redis indexes), not a second warehouse.

## Host daemons (systemd, not Compose)

There is **one** host **Postgres** daemon and **one** host **Redis** daemon. Both are managed by **systemd** (`postgresql`, `redis-server`). They start with the machine. There is **not two** of either process, and they are **not in RackNerd Compose**.

A further channel is another database name and another Redis DB index on those same daemons, not another systemd unit.

## Channel tenancy

| Channel | Postgres DB | Redis DB |
| --- | --- | --- |
| gaming | clipfarm_gaming | 1 |
| crypto | clipfarm_crypto | 0 |
| misc | clipfarm_misc | 2 |

Roles do not share passwords. Credentials live in host env files outside git, not in this tree.

## App plane (Docker)

`compose.yaml` in this folder is the VPS app plane: FastAPI (`uvicorn door.main:app`) and the **upload** RQ worker only. The host **upload crontab** (cadence clocks that `POST` the upload door) is **Stage 6.5**, not this Stage 6 layout proof.

Postgres and Redis stay on the host. Stage 3 `compose.yaml` on the laptop may still run them as service containers; that file is a local wipe story and is not this layout.

The cook RQ worker, ffmpeg, Whisper, YOLO, and pywebview stay on the GPU laptop.

## Control plane: Tailscale overlay, SSH tunnel fallback

The GPU box reaches **host** Postgres and Redis over **Tailscale**. Those daemons bind to the overlay, **not** to a public `0.0.0.0`.

An **SSH tunnel** is the **fallback** when Tailscale is down. It is not a second design.

**Setup walkthrough:** [`TAILSCALE.md`](TAILSCALE.md) and `tailscale-postgres.sh` (Postgres listen + `pg_hba` for `100.64.0.0/10`).

Publish the FastAPI door only on `127.0.0.1` (or a Tailscale address). Do not publish Compose ports on `0.0.0.0`.

## Playwright Chromium

Playwright is not resident. **At most one** Playwright **Chromium** browser on the VPS, and only while that channel's upload **fallback** is on. A second Chromium plus a second Postgres is how this machine dies.

## Files

| File | Owns |
| --- | --- |
| `compose.yaml` | VPS app plane: FastAPI and the upload RQ worker. Postgres and Redis are not in this file. |
| `clipfarm-upload@.service` | systemd template for the upload worker. |
| `cadence/` | Host crontab example and the note for Stage 6.5. The clock is cron, not this Compose file. The code it runs is `cadence/` at the repo root. |
| `health-remote.sh` | VPS health probe. From the laptop: `Get-Content ops/racknerd/health-remote.sh -Raw | ssh racknerd bash -s`, or run `ops/desktop/probe-studio.ps1`. |

**Windows:** do not pass a PowerShell here-string as extra `ssh` arguments with `bash -s` — remote bash waits on stdin and hangs. Pipe the script file into `ssh … bash -s` instead.
