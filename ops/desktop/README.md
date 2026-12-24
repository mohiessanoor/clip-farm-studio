# desktop

Windows launcher for the pywebview frame (soft require).

Install once: `pip install -r requirements-desktop.txt`. Without that package, use a browser on `http://127.0.0.1:<port>` — OpenClaw still runs in the till.

| File | Owns |
| --- | --- |
| `launch.ps1` | Start the desktop shell against the local till. |
| `start-autonomous.ps1` | Docker: Postgres, Redis, till. **Stop** the Compose cook worker. Reconcile Redis tickets. Host: `python -m rail` (GPU path). |
| `reconcile_rail.py` | Hang RQ tickets for `PENDING` ledger rows; clear zombie `started` jobs after a crash. |
| `watch-autonomous.ps1` | If till or cook died, rerun `start-autonomous.ps1`; else reconcile, then `python -m handoff once` (log: `.agent/handoff.log`). |
| `install-autostart.ps1` | Logon task that runs `start-autonomous.ps1` (hidden window). |
| `install-watchdog.ps1` | Registers `watch-autonomous.ps1` every 10 minutes (hidden window). Re-run after pulling script changes. |
| `install_shortcut.ps1` | Put a shortcut where the operator can find it. |
| `probe-studio.ps1` | Automation-safe laptop + VPS health (till, LOCAL_QWEN, piped `health-remote.sh`). Exit 1 on failure. |
| `probe_local_qwen.py` | Called by `probe-studio.ps1` for a minimal Ollama generation check. |
| `ping-all.ps1` | Full matrix: Docker, cook worker, `.env`/paths, handoff wiring, `ping_dependencies.py`, then `probe-studio.ps1`. |
| `ping_dependencies.py` | Laptop env, Postgres, Redis, Ollama, config/library paths, optional VPS DB/SSH sync host. |

The till has to be listening on `127.0.0.1` before the window opens. The cook is a different process (`python -m rail`). Do not run the Compose `worker` service on the laptop GPU box; it uses CPU torch and breaks `torchaudio`.

On this Windows laptop the workshop pins Whisper, YOLO, and the aligner to **`device="cpu"`** (AMD GPU — no CUDA torch path). A health check that warns `torch.cuda.is_available()` is expected false here; cook throughput is CPU-bound by design.

`start-autonomous.ps1` stops WSL `redis-server` before Compose so **127.0.0.1:6379** is the studio queue. Restart WSL Redis when you need the factory window again.

**Cook-done handoff.** After `COMPLETED`, the worker runs `handoff.run_once()`: library, listings, rsync, then **mirror job rows** into **`CLIP_FARM_VPS_DATABASE_URL`** (`clipfarm_misc`) with clip paths on the VPS tree, so misc cadence/upload can POST. Optionally set `CLIP_FARM_CADENCE_AFTER_SYNC=1` to SSH **`cadence once`** per platform on RackNerd. Required: `CLIP_FARM_SYNC_REMOTE` and `CLIP_FARM_VPS_DATABASE_URL` (Postgres reachable from the laptop, often via Tailscale). Restart the cook worker after `.env` changes. Watchdog catch-up logs to `.agent/handoff.log`.

Local listing / OpenClaw Qwen uses Ollama on `127.0.0.1:11434`. Default model tag is `qwen2.5:latest` (`LOCAL_QWEN_MODEL` in `.env` overrides).

**Pop-up console:** If a PowerShell window keeps flashing Docker / `recovered_orphans`, the **watchdog** or **logon** scheduled task is re-running `start-autonomous.ps1` in a visible host. Re-register with hidden execution:

```powershell
.\ops\desktop\install-autostart.ps1
.\ops\desktop\install-watchdog.ps1
```

Startup detail goes to `.agent/start-autonomous.log` (use `start-autonomous.ps1 -VerboseLog` when starting by hand and you want console output).

**Automation probe** (Task Scheduler, CI, after deploy):

```powershell
cd <repo>
.\ops\desktop\probe-studio.ps1 -SkipEnsureEnv   # fast: no .env edits
.\ops\desktop\probe-studio.ps1 -SkipOllamaLive # skip live Ollama generation
.\ops\desktop\probe-studio.ps1 -SkipVps          # laptop only
```

Exit **0** = pass, **1** = at least one check failed. Remote checks pipe `ops/racknerd/health-remote.sh` over **UTF-8 stdin** to `ssh … bash -s` (safe on Windows; do not use PowerShell here-strings as extra `ssh` arguments).
