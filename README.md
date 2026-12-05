# Clip Farm Studio — learning journey

This file is the build order. The finished product is specified in `SPEC.md`. When this file and the spec disagree about the end state, the spec wins. When they disagree about what to build this week, this file wins.

Third project on the studio path. Folder: `studio-pipeline/clip-farm-studio`.

Curriculum map: `../README.md` (clash rulings live there; do not re-open the old TIER doc as law). Precursors are katas; **copy ideas, not their git trees.**

**Language:** Python only. FastAPI is the door; RQ is the rail; modules in the worker are the workshop.

---

## What exists in the world

One person, one machine, one studio. A source is a URL or a file under a known folder: one stream. Work is slow (download, transcribe, cut). At most one job uses the GPU at a time.

This is a **clip farm**. One stream goes in. Several artefacts come out: short clips, about a minute each, cut for posting. A job that ships a single file is not the end state. The first honest proof is still a file on disk you can play. Upload to a platform is a later adapter, not the front door.

---

## Mental model

```
you --door--> FastAPI --ticket--> Redis/RQ --workshop--> worker process
                  |                    |                      |
                  +--ledger: Postgres <-+-- worker writes -----+
                  |
                  +--window: SSE (progress)
```

- **API process** — ingest + orchestration + telemetry. Does not call ffmpeg.
- **Worker process** — one process, several modules: probe, audio/transcript, landmarks, captions, render.
- **Postgres** — ledger. Canonical `PENDING | PROCESSING | COMPLETED | FAILED` plus `current_step`.
- **Redis** — conveyor (RQ) and pub/sub for SSE. Not history.

**Pattern:** orchestrator + worker. **When good:** work is long and must not sit inside the HTTP request. **When bad:** five FastAPI “microservices” on one laptop with concurrency 1.

**Tradeoff:** two processes and two data stores. You gain a crash boundary. You lose “one `uvicorn` does the render” — that would be the till cooking. Same language is not an excuse to merge the processes.

---

## Stages inside this folder (do not skip)

| Stage | In | Out |
|---|---|---|
| **1 — Media worker** | Probe; extract 16 kHz mono wav (≤ 4 h); 10-minute flac listen clips; Gemini **Files API** script; aligner stamps clocks; simple burn-in. `workshop/transcribe.py` is off the happy path. Landmarks / kinetic `.ass` later. | FastAPI, Postgres, Playwright, Docker |
| **2 — Orchestration** | **Now:** `Job` + `Source` types (no HTTP). Next: FastAPI, Pydantic, RQ, SSE, Postgres ledger, allowlisted path or URL, worker concurrency 1, queue depth ≤ 5 | Playwright, Docker GPU |
| **3 — Full slice** | Docker Compose (API, worker, Redis, Postgres); GPU passthrough when you actually render on GPU; several ~1 min clips from one stream (non-overlapping, duration-checked); Playwright upload of **one artefact** as an output adapter **from the cook disk** | Multi-tenant, account rotation, Redis cluster, fake `users` table, Node, Tailscale, rsync to RackNerd |
| **4 — Signals** | Chat, semantic, vision, annotated script, selector matrix. YOLO at 2 FPS. | Discovery, eval harness, `aigateway`, the Qwen POST gate, Tailscale/rsync |
| **4.5** | Two proofs: (1) Qwen gate in `workshop/vision.py` — at most 40 OpenRouter POSTs per job, ≥ 15 s apart, spread across the YOLO log, ungated hits empty-labelled. (2) `aigateway` — authentication, SDK/client construction, HTTP transport, JSON extraction, response decoding only. | LiteLLM, a model chooser inside the gateway, Tailscale, rsync, the RackNerd layout |
| **5 — Discovery** | Unattended candidates and admission | Eval harness, Transport / Sync, RackNerd layout |
| **6 — Handoff, then UI** | Two proofs, then the page. (1) Transport / Sync — Tailscale (SSH tunnel fallback), cook worker local, `rsync` of `clips/` after `COMPLETED`, upload refused until that copy exists. (2) RackNerd layout — host systemd Postgres + Redis (one each); `clipfarm_gaming` / Redis DB 1 and `clipfarm_crypto` / Redis DB 0; Docker only for FastAPI and the upload worker. Then one Jinja2 job component, page + SSE. | S3/R2/NFS, a public Redis, a second Postgres on the VPS, cook ffmpeg on RackNerd, eval harness |
| **7 — Eval harness (final)** | Fixed set of **5–10 real stream clips** (local, not git); structured per-step telemetry; Postgres **cost ledger** (tokens/requests/estimated cost per provider). Does not upload. Does not retune the selector in the same run. | CI that holds media + keys; prompt-ops product; a second farm |

GitHub Actions is not its own door. The cloud rhythm puts CI after a container exists, which in this folder is Stage 3 Compose. Inside Stage 2 the workflow earns its place at the **ledger** slice, when `POST` writes a Postgres row and the test has to bring an empty database with it.

Before that slice, a workflow only re-runs the door, job, and source tests. A laptop and a runner are the same kind of check. At the ledger, the runner starts Postgres as a service container, creates the `jobs` table from scratch, and runs those tests against it. A laptop pass can mean the table was already there. Redis joins this same workflow when enqueue is real.

The worker walk stays off the workflow. ffmpeg, a sample show, and `GEMINI_API_KEY` would make the runner a second studio. The push check is the till and the book. A captioned file stays a proof you run locally. The Stage 7 eval harness is that local proof, grown up: a named fixture set and a cost ledger, still not a GitHub Action.

**When good:** the failure is “this only works because my database was already here.” **When bad:** the workflow holds the Gemini key and a source video, and a red cross is read as a bad edit.

---

## This week — Stage 4.5 (Discovery is paused)

Stage 5 has started. Stage 4.5 is the Qwen gate and `aigateway`. Transport / Sync and the RackNerd layout are **Stage 6**, after Discovery, and before the Jinja page. Do not mark Stage 5 done until these two proofs are green, in this order:

1. **Qwen gate** in `workshop/vision.py` (40 POSTs, ≥ 15 s, spread). Tests fail while every hit still POSTs.
2. **`aigateway`** — auth, client, transport, JSON, decode only.

Stage 6, in this order, after Discovery:

1. **Transport / Sync** — Tailscale, local cook, `rsync` of `clips/` after `COMPLETED`. Upload refused until that copy exists.
2. **RackNerd layout** — one host Postgres, one host Redis; two databases and two Redis DBs; Docker for FastAPI and upload only. Not two Compose stacks.
3. **UI** — one Jinja2 job component, page + SSE.

Unattended post from RackNerd without that copy is a skipped door until Stage 6.

---

## Types and doors (target)

| Thing | Kind | Job |
|---|---|---|
| Job | Entity | Identity + coarse status + `current_step`. Worker moves it. API creates it and shows it. |
| Source | Value | `sourceType: "url" \| "path"`. Path must sit under media root. |
| Probe JSON | Value | Contract from precursor B. Illegal if required facts missing. |
| Script | Fact | Text from **Gemini** (what was said). No clocks. Gemini's job is to name the passage worth cutting. |
| Transcript + timestamps | Fact | Script **aligned** to the wav. The aligner owns the in-point and the out-point. `transcript_from_words` refuses `end > duration`. |
| Highlight segments | Value | The cut list for one stream. Each span is about a minute, non-overlapping, and inside the probe duration. Built from transcript clocks. A later slice. |
| Generated clip | Entity | One artefact: a path on disk. A job has **many**. `COMPLETED` with an empty artefact list is illegal. |
| Clip sync | Door (Stage 6) | After `COMPLETED`, `rsync` of that job's `clips/` to the RackNerd tree the upload worker may read. Not a recut. |
| Scoped credentials | Config (`config/credentials.py`, `config/loader.py`) | Narrow frozen dataclasses per provider (`ScriptCredentials`, `SemanticCredentials`, `ChatCredentials`, `VisionCredentials`, `FramingCredentials`, `YouTubeCredentials`, `InstagramCredentials`, `TikTokCredentials`), popped from `os.environ` once at the composition root. Secret fields use `field(repr=False)`. **No global Settings/AppConfig. No users table.** |
| AI gateway | Module (`aigateway`) | Owns **only** authentication, SDK/client construction, HTTP transport, JSON extraction, response decoding. Providers still own prompt, fallback, signal mapping, and domain policy. |

Job status is a **closed set** (enum). `current_step` is a second closed set (probe, extract, script, align, captions, render, …). Do not smash them into one string.

**Domain, when that slice comes.** A job holds a list of artefacts, not one `output_path`. `generated_clips` is one row per clip. Do not make that change in the same step as the till, the ledger, or the rail. Today's `Job` still has a single `output_path`. Leave the type alone until the artefact slice.

---

## Transcript authority (locked — option B)

Whisper is a **clapperboard**, not the editor. Gemini and the aligner are here so the razor knows where a clip starts and where it ends. The burned-in full-length captions are those same clocks made visible. They are a workshop proof, not the artefact this studio ships.

```
audio.wav (16 kHz mono, ≤ 4 h)
  → listen/clip_*.flac (10 min slices) → Files API → Gemini → script.json (words, no times)
  → aligner (Whisper-family forced align on the wav) → transcript.json
```

- Gemini must not emit caption clocks. If it does, **throw them away**.
- Do not `from_bytes` a whole show. Upload listen clips; delete the remote file after each clip.
- Do not “fix” Whisper text and keep Whisper’s old `start`/`end` (desync).
- `workshop/transcript.py` stays the contract. `workshop/transcribe.py` is not on the happy path.
- Script credentials (e.g., `GEMINI_API_KEY`, `DEEPSEEK`, `WHISPER_LARGE_V3_TURBO`, `UNIVERSAL_2`): local `.env` / instance config (**not git**), popped once at the composition root into `ScriptCredentials` and passed into `workshop/script.py`, which calls `aigateway` for each ear—never `os.environ`, never `genai.Client` inside `script.py`.

---

## Vision spine (later)

YOLO is not a door in Stage 2 or Stage 3. It joins after this studio is complete. The library is `ultralytics` (the PyPI project named `yolo` is an unrelated AWS tool and is not a dependency).

YOLO samples **2 frames per second** and logs every detection as a timestamped event: what was seen, and when. That log is a third spine. Whisper is the words. Chat is the crowd. YOLO is what the picture contained. Qwen names at most 40 of those hits, at least 15 seconds apart, spread across the log. The rest keep an empty label. The three spines are written onto one master timeline, an annotated script. None of them chooses a cut.

Gemini reads that annotated script and returns the **top 5** highlights. ffmpeg cuts those five. Gemini then watches each clip and nudges the in-point and the out-point so the frame does not crop a subject and the clip does not start or end awkwardly. A detection time is evidence, the same kind of mark as a chat peak. The nudge still has to land on a legal word boundary from the transcript.

**Pattern:** another signal, then the same selector. **When good:** the picture can show a face, a goal, or an object the transcript never names. **When bad:** a bounding box becomes the razor, or vision sampling is added before the studio can already cut a legal clip.

**Tradeoff:** two frames a second will miss a blink and will stay cheap. A full frame rate would see more and would compete with Whisper and ffmpeg for the one GPU. Vision sampling does not overlap a cook. One OpenRouter POST per YOLO hit would bill a 4-hour file into tens of thousands of calls; the 40 / 15 s gate is the describer, not the sampler.

---

## Persistence

- **Postgres:** `source_videos`, `jobs`, `generated_clips`. One stream, many clip rows. The `jobs` table's single `output_path` is the stand-in until the artefact slice. Schema via migrations **when** this app needs to keep data across changes — not on the first empty table if you are still wiping locally, but do not pretend RQ is the archive. On RackNerd: **one** host Postgres; `clipfarm_gaming` and `clipfarm_crypto` are databases, not servers. Stage 3 Compose on the laptop may still run a Postgres service container.
- **Redis:** RQ + progress pub/sub. On RackNerd: **one** host Redis, no cluster, no Redis container. Gaming is DB 1, crypto is DB 0. Stage 3 Compose on the laptop may still run a Redis service container.
- **Disk:** `render_{jobId}/` under a known scratch root. try/finally + sweeper. Not a database transaction.

**Split-brain rule:** if RQ says started and Postgres says `PENDING`, the worker failed to write the ledger — that is a bug, not “eventual consistency.” Fix the door (worker writes both, or outbox), do not add a sync daemon on day one.

---

## Concurrency (locked)

- Admission: at most **5** jobs waiting.
- Media worker: **1**. Whisper and ffmpeg **never** share the GPU in overlapping jobs (they do not overlap at all).
- Browser (Stage 3): **1** persistent context **or** job-scoped Playwright + saved `storage_state`. Pick one before coding it. Default recommendation: saved `storage_state`, job-scoped — workers come and go; an always-on browser is a second daemon. On RackNerd, at most **one** Chromium on the box, and only while that channel's fallback is on.

---

## Telemetry

SSE only. Worker publishes progress; API subscribes and forwards. The UI does not own job state.

---

## Security / habits

- Validate JSON at the FastAPI door (Pydantic, strict).
- Allowlist local paths. Do not `ffmpeg` a path the client invented anywhere on disk.
- Subprocess argv for ffmpeg/ffprobe/yt-dlp/streamlink/auto-editor/cloudflared/Xvfb, never string-concat, always passing `env=safe_subprocess_env()` (`PATH`, `HOME`, `TMPDIR` allowlist) so child processes never inherit studio secrets.
- No ambient authority: `config.env.load_env()` runs only at the composition root (`workshop/__main__.py` CLI or `rail/__main__.py` worker). `config/loader.py` extracts secrets via `os.environ.pop(...)` into narrow frozen dataclasses in `config/credentials.py` (`field(repr=False)` on secret fields, `__post_init__` refusing empty multi-key objects). Provider modules never import `config.env` or read secrets from `os.environ`. Vendor HTTP/SDK clients live only in `aigateway`.
- Gemini script is untrusted text. Aligner times are untrusted clocks until `transcript_from_words`. Never burn Gemini’s own timestamps.
- Session cookies and upload tokens live on your machine; they are secrets. Not in git.
- Single-tenant means **you**, not “auth can wait so we skip allowlists.”

---

## Out of scope (whole folder, unless a later stage names it)

Node, Fastify, BullMQ, Celery, multi-user, multi-account rotation, fingerprint-evasion as a product, WebSocket, five Python containers, `users` table, ranked **and** overlapping highlights as two simultaneous invariants, calling `/tmp` cleanup transactional, LiteLLM-as-a-platform, LangChain, a second brain inside `aigateway`, S3/R2 as the clip store, NFS, a public Redis, one OpenRouter POST per YOLO frame, a second Postgres or Redis process on RackNerd, Postgres or Redis in RackNerd Compose.

---

## Build order reminder

Domain (job, source, probe contract) → worker that can mark in and out → ledger + API → several clips on disk → compose → upload one artefact from the cook disk → signals → **Stage 4.5** (Qwen gate, `aigateway`) → discovery → **Stage 6** (Tailscale + rsync, host Postgres/Redis + Docker till/upload, then the UI) → **eval harness** (5–10 real clips, telemetry, cost ledger).

Do not start Stage 6 because Discovery feels underway. Stage 4.5 first. Do not steal Tailscale, rsync, or the RackNerd layout into Stage 4.5. Do not steal the eval harness into Stage 1 unit tests. Do not grow `aigateway` into a model chooser. Do not rewrite `Job` into a list of artefacts in the same step as the rail. A playable clip on disk is progress. Several of them, cut from one stream, is the product. A cost row is not a clip.
