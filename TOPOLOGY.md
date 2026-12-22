# Clip Farm Studio — topology

Map of this folder. This file says where the code for each door lives. Each package has its own `README.md`.

## Law docs

| Path | Role |
| --- | --- |
| [`SPEC.md`](SPEC.md) | Source of truth. Finished product. Wins on system behaviour. |
| [`README.md`](README.md) | Project overview. |
| [`JOURNEY.md`](JOURNEY.md) | Historical build order. Stage history and rationale for boundaries; not an operational spec. |
| [`AGENTS.md`](AGENTS.md) | Short entry for a later agent. |
| This file | Folder map: which package owns which door. |
| [`tests/traceability.yml`](tests/traceability.yml) | Behaviour governance (FR/INV/IMP → proofs). |
| [`tests/corpus/`](tests/corpus/) | Replay governance (deterministic JSON fixtures). |

One person, one channel per instance. Python only. The laptop cooks. RackNerd posts.

## Two machines

| Machine | What runs there |
| --- | --- |
| Laptop (GPU) | Cook worker (`python -m rail`), discovery, listing, sync, pywebview. ffmpeg, Whisper, and YOLO stay here. |
| RackNerd (4 vCPU / 4 GB) | One host Postgres, one host Redis, Docker for the till and the upload worker, host crontab for cadence, at most one Playwright Chromium while a channel's TikTok fallback is on. |

Three instances share those two host daemons. They do not share a database.

| Channel | Till | Postgres | Redis DB |
| --- | --- | --- | --- |
| crypto | `127.0.0.1:8000` | `clipfarm_crypto` | 0 |
| gaming | `127.0.0.1:8001` | `clipfarm_gaming` | 1 |
| misc | `127.0.0.1:8002` | `clipfarm_misc` | 2 |

The laptop library is outside this repo: `clip farm videos/` (`CLIP_FARM_VIDEOS_DIR`), with `source videos/`, `clips/successful/`, and `clips/unsuccessful/`.

## Processes

| Name in the docs | Entry | Role |
| --- | --- | --- |
| Till | `uvicorn door.main:app` | Files a job, serves the page, streams SSE, accepts an upload POST. |
| Cook worker | `python -m rail` | RQ queue `studio`. Runs the workshop and writes the ledger. One job at a time. |
| Upload worker | `python -m rail upload` | RQ queue `studio-upload`. Posts a clip it was given. Never pops a cook job. |
| Cook CLI | `python -m workshop <media-file>` | Same workshop, one file, no queue. |
| Discovery | `python -m discovery once` | Finds candidates. An operator starts it. It is not on a clock. |
| Listing | `listing` | Writes `listing.json` beside a clip that is going up. |
| Sync | `python -m sync --remote <dest> <mp4> ...` | rsync of mp4 + `listing.json` to the VPS, then deletes the laptop copies that landed. |
| Cadence | `python -m cadence once ...` | One cron tick. Picks one clip already on the VPS and POSTs the till's upload door. |
| Desktop | `python -m ui` | pywebview frame around `http://127.0.0.1`. |
| Operator MCP | `python -m operator_mcp` | stdio JSON-RPC. Read-only tools. |
| Eval | `eval` | Reads cook telemetry into the cost ledger. |

`config.env.load_env()` runs only in `workshop/__main__.py`, `rail/__main__.py`, `discovery/__main__.py`, `sync/__main__.py`, and `library/__main__.py`. Provider modules receive a frozen credential object. They do not read `os.environ`.

## How a clip moves

```
discovery          candidates in Postgres
rail.admit         PENDING job + RQ ticket     (till POST /jobs uses the same filing)
workshop.render    probe → wav → script → align → signals → select → cut → frame
ledger             jobs, signals, decisions, generated_clips
listing            listing.json beside the five that go up
sync               those five land on RackNerd; laptop copies of them go away
cadence            cron POSTs POST /jobs/{id}/clips/{clipId}/upload
rail upload        queue studio-upload → upload/ publishers
upload             YouTube Data API, Instagram Graph, TikTok Studio
```

Evidence moves forward. Semantic and chat suggest moments. The selector in `workshop/select.py` is the only chooser of a cut. Vision labels kept windows after select. Upload posts a file that already exists.

Operator questions take another path, and they do not cook:

```
search bar → ui/openclaw.py → door/search.py
QUERY      → operator_mcp → query → ledger/inspect.py   (SELECT)
WATCH      → that job's SSE
LINK/FILE  → wait for the operator to confirm
```

## Packages

| Folder | Owns | Open when you are changing |
| --- | --- | --- |
| [`domain/`](domain/README.md) | Frozen types: job, source, clip, signal, decision, candidate, shelf, library, cost, upload | A fact's shape, a status, a legality rule |
| [`workshop/`](workshop/README.md) | The cook: acquire, probe, script, align, signals, select, cut, frame | A step on the clip path |
| [`aigateway/`](aigateway/README.md) | Vendor HTTP and SDK clients, JSON extraction, quotas | Auth, transport, or a provider response decode |
| [`config/`](config/README.md) | `.env` load, credential dataclasses, subprocess env scrub | A secret, a credential type |
| [`door/`](door/README.md) | FastAPI till: health, jobs, SSE, upload POST, search page | An HTTP route or the HTML shell |
| [`ledger/`](ledger/README.md) | Postgres reads and writes | A table, a bound query |
| [`rail/`](rail/README.md) | RQ queues, admit, worker, SSE shouts, sweeper | The ticket, concurrency 1, a dead worker |
| [`discovery/`](discovery/README.md) | YouTube, Twitch, Kick lists; taste; seats; admission | What gets a job |
| [`listing/`](listing/README.md) | Title, description, allowlisted hashtags, `listing.json` | Copy beside the mp4 |
| [`sync/`](sync/README.md) | rsync handoff | What leaves the laptop |
| [`handoff/`](handoff/README.md) | Cook-done chain: library, listings for publish, rsync (`CLIP_FARM_SYNC_REMOTE`) | What runs after a cook completes |
| [`upload/`](upload/README.md) | Platform publishers | How a clip is posted |
| [`cadence/`](cadence/README.md) | One cron tick against the existing upload door | When a post is requested |
| [`ui/`](ui/README.md) | pywebview, OpenClaw | The desktop search bar |
| [`query/`](query/README.md) | Read models for the operator | What a question is allowed to see |
| [`operator_mcp/`](operator_mcp/README.md) | stdio MCP tools, all reads | A new inspect tool |
| [`eval/`](eval/README.md) | Fixture catalog, telemetry ingest, and labelled Recall@5 on frozen `decisions.json`. Copies cost figures the cook already wrote. | Stage 7 measurement |
| [`ops/`](ops/README.md) | Desktop launcher and the RackNerd layout | How a machine is started |
| [`tests/`](tests/README.md) | Proofs, traceability map, replay corpus | A door that must keep failing for the right reason |
| [`media/`](media/README.md) | Local sample inputs | A file to cook by hand |
| [`compliance/`](compliance/README.md) | Posting rules taken from the platform pages | Whether a publisher is allowed to do what it does |
## Root files

| File | Owns |
| --- | --- |
| `requirements.txt` | Python dependencies for a local install. |
| `Dockerfile` | Cook image (`clip-farm-studio:cook`): Python 3.13, ffmpeg, CPU torch, then the till and workshop packages. It copies `handoff/`, `library/`, and `sync/` because the worker imports the handoff, but ships no rsync. It does not copy `cadence/` or `eval/`. |
| `compose.yaml` | Laptop Stage 3: Postgres, Redis, till, cook worker. Ports bind to `127.0.0.1`. This is a wipe story. It is not the RackNerd layout. |
| `compose.review.yaml` | Reviewer demo: Postgres, Redis, till, seeded book. Host port `127.0.0.1:8003`. No cook worker. |
| `.github/workflows/clip-farm.yml` | On push and pull request: empty Postgres 16, empty Redis 7, `python -m pytest tests -q`. No ffmpeg cook, no sample show, no provider key. |

## Boundaries worth remembering

- The till never calls ffmpeg, ffprobe, yt-dlp, auto-editor, Gemini, YOLO, the aligner, Playwright, `aigateway`, or a platform upload API. QUERY may call an injected **local** Qwen client (`local_qwen`) from `door/search_policy.py` (read-only inspect routing). `ui/` never imports `aigateway`.
- `aigateway` is the only importer of the vendor LLM clients. It does not choose a model, write a prompt, or read `os.environ`. YOLO stays local. YouTube, Graph, and TikTok stay in `upload/`. Twitch, YouTube Data, and Kick discovery clients stay in `discovery/`.
- `workshop/transcribe.py` is off the happy path. Words come from `workshop/script.py`. Clocks come from `workshop/align.py`.
- `workshop/openrouter.py` prepares vision JSONL. `aigateway/openrouter.py` posts it.
- `listing` does not call `aigateway`. Description may use an **injected local Qwen** client (`listing/description.py`); hashtags stay allowlist + local tokens.
- `query`, `ledger/inspect.py`, and `operator_mcp` only SELECT. They do not admit, cook, sync, upload, or confirm.
- A missing listing blocks sync and upload. Cadence does not invent a second upload API.
- Subprocess argv for ffmpeg, ffprobe, yt-dlp, streamlink, auto-editor, cloudflared, and Xvfb. Children get `safe_subprocess_env()` from `config/loader.py`.

## Leave these alone

`_tmp_*`, `_tt_*`, `_tiktok_wire.py`, `out/` (cook trays), `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.upload-config`, `.sessions`, `InstallationLog.txt`. Secrets and session files stay off git.
