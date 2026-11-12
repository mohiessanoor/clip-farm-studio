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
| **3 — Full slice** | Docker Compose (API, worker, Redis, Postgres); GPU passthrough when you actually render on GPU; several ~1 min clips from one stream (non-overlapping, duration-checked); Playwright upload of **one artefact** as an output adapter | Multi-tenant, account rotation, Redis cluster, fake `users` table, Node |

GitHub Actions is not its own door. The cloud rhythm puts CI after a container exists, which in this folder is Stage 3 Compose. Inside Stage 2 the workflow earns its place at the **ledger** slice, when `POST` writes a Postgres row and the test has to bring an empty database with it.

Before that slice, a workflow only re-runs the door, job, and source tests. A laptop and a runner are the same kind of check. At the ledger, the runner starts Postgres as a service container, creates the `jobs` table from scratch, and runs those tests against it. A laptop pass can mean the table was already there. Redis joins this same workflow when enqueue is real.

The worker walk stays off the workflow. ffmpeg, a sample show, and `GEMINI_API_KEY` would make the runner a second studio. The push check is the till and the book. A captioned file stays a proof you run locally.

**When good:** the failure is “this only works because my database was already here.” **When bad:** the workflow holds the Gemini key and a source video, and a red cross is read as a bad edit.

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
| Studio config | Config | Paths, later cookie file. **No users table.** |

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
- Gemini API key: env/local config, **not git**.

---

## Vision spine (later)

YOLO is not a door in Stage 2 or Stage 3. It joins after this studio is complete. The library is `ultralytics` (the PyPI project named `yolo` is an unrelated AWS tool and is not a dependency).

YOLO samples **2 frames per second** and logs every detection as a timestamped event: what was seen, and when. That log is a third spine. Whisper is the words. Chat is the crowd. YOLO is what the picture contained. The three spines are written onto one master timeline, an annotated script. None of them chooses a cut.

Gemini reads that annotated script and returns the **top 5** highlights. ffmpeg cuts those five. Gemini then watches each clip and nudges the in-point and the out-point so the frame does not crop a subject and the clip does not start or end awkwardly. A detection time is evidence, the same kind of mark as a chat peak. The nudge still has to land on a legal word boundary from the transcript.

**Pattern:** another signal, then the same selector. **When good:** the picture can show a face, a goal, or an object the transcript never names. **When bad:** a bounding box becomes the razor, or vision sampling is added before the studio can already cut a legal clip.

**Tradeoff:** two frames a second will miss a blink and will stay cheap. A full frame rate would see more and would compete with Whisper and ffmpeg for the one GPU. Vision sampling does not overlap a cook.

---

## Persistence

- **Postgres:** `source_videos`, `jobs`, `generated_clips`. One stream, many clip rows. The `jobs` table's single `output_path` is the stand-in until the artefact slice. Schema via migrations **when** this app needs to keep data across changes — not on the first empty table if you are still wiping locally, but do not pretend RQ is the archive.
- **Redis:** RQ + progress pub/sub. One instance, no cluster.
- **Disk:** `render_{jobId}/` under a known scratch root. try/finally + sweeper. Not a database transaction.

**Split-brain rule:** if RQ says started and Postgres says `PENDING`, the worker failed to write the ledger — that is a bug, not “eventual consistency.” Fix the door (worker writes both, or outbox), do not add a sync daemon on day one.

---

## Concurrency (locked)

- Admission: at most **5** jobs waiting.
- Media worker: **1**. Whisper and ffmpeg **never** share the GPU in overlapping jobs (they do not overlap at all).
- Browser (Stage 3): **1** persistent context **or** job-scoped Playwright + saved `storage_state`. Pick one before coding it. Default recommendation: saved `storage_state`, job-scoped — workers come and go; an always-on browser is a second daemon.

---

## Telemetry

SSE only. Worker publishes progress; API subscribes and forwards. The UI does not own job state.

---

## Security / habits

- Validate JSON at the FastAPI door (Pydantic, strict).
- Allowlist local paths. Do not `ffmpeg` a path the client invented anywhere on disk.
- Subprocess argv for ffmpeg/ffprobe/yt-dlp, never string-concat.
- Gemini script is untrusted text. Aligner times are untrusted clocks until `transcript_from_words`. Never burn Gemini’s own timestamps.
- Session cookies for Stage 3 upload live on your machine; they are secrets. Not in git.
- Single-tenant means **you**, not “auth can wait so we skip allowlists.”

---

## Out of scope (whole folder, unless a later stage names it)

Node, Fastify, BullMQ, Celery, multi-user, multi-account rotation, fingerprint-evasion as a product, WebSocket, five Python containers, `users` table, ranked **and** overlapping highlights as two simultaneous invariants, calling `/tmp` cleanup transactional.

---

## Build order reminder

Domain (job, source, probe contract) → worker that can mark in and out → ledger + API → several clips on disk → compose → upload one artefact.

Do not start Stage 3 because Docker feels like progress. Do not rewrite `Job` into a list of artefacts in the same step as the rail. A playable clip on disk is progress. Several of them, cut from one stream, is the product.
