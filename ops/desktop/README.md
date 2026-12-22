# desktop

Windows launcher for the pywebview frame (soft require).

Install once: `pip install -r requirements-desktop.txt`. Without that package, use a browser on `http://127.0.0.1:<port>` — OpenClaw still runs in the till.

| File | Owns |
| --- | --- |
| `launch.ps1` | Start the desktop shell against the local till. |
| `start-autonomous.ps1` | Docker: Postgres, Redis, till. **Stop** the Compose cook worker. Reconcile Redis tickets. Host: `python -m rail` (GPU path). |
| `reconcile_rail.py` | Hang RQ tickets for `PENDING` ledger rows; clear zombie `started` jobs after a crash. |
| `watch-autonomous.ps1` | If till or cook died, rerun `start-autonomous.ps1`; else reconcile only. |
| `install-autostart.ps1` | Logon task that runs `start-autonomous.ps1`. |
| `install-watchdog.ps1` | Registers `watch-autonomous.ps1` every 10 minutes. |
| `install_shortcut.ps1` | Put a shortcut where the operator can find it. |

The till has to be listening on `127.0.0.1` before the window opens. The cook is a different process (`python -m rail`). Do not run the Compose `worker` service on the laptop GPU box; it uses CPU torch and breaks `torchaudio`.

On this Windows laptop the workshop pins Whisper, YOLO, and the aligner to **`device="cpu"`** (AMD GPU — no CUDA torch path). A health check that warns `torch.cuda.is_available()` is expected false here; cook throughput is CPU-bound by design.

`start-autonomous.ps1` stops WSL `redis-server` before Compose so **127.0.0.1:6379** is the studio queue. Restart WSL Redis when you need the factory window again.

Local listing / OpenClaw Qwen uses Ollama on `127.0.0.1:11434`. Default model tag is `qwen2.5:latest` (`LOCAL_QWEN_MODEL` in `.env` overrides).
