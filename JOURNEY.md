# Clip Farm Studio — historical build order

Parked journey doc. Project overview lives in [`README.md`](README.md). Live product behaviour lives in [`SPEC.md`](SPEC.md).

This document records the staged construction plan used during the development of Clip Farm Studio. The repository follows the completed architecture in SPEC. Stages below are engineering history and rationale for boundaries — not an open checklist, and not the operational specification. When this file and SPEC disagree about system behaviour, SPEC wins.

Several rules in the finished product began as build-order constraints:

- Discovery emits candidates but does not admit jobs.
- Providers emit evidence but do not make decisions.
- The selector is the sole clip-selection authority.
- Upload is an output adapter, not part of the cook.
- Heavy media processing stays out of the API process.
- `aigateway` owns transport only, not domain policy.
- Evidence flows forward only: candidate → admission, signal → selector, clip → upload.

**Law docs:** [`SPEC.md`](SPEC.md) · [`README.md`](README.md) · [`TOPOLOGY.md`](TOPOLOGY.md) · this file · [`AGENTS.md`](AGENTS.md). Behaviour governance: [`tests/traceability.yml`](tests/traceability.yml). Replay: [`tests/corpus/`](tests/corpus/).

Folder: `studio-pipeline/clip-farm-studio`. Clash rulings: [`../README.md`](../README.md). Precursors are reference only.

**Language:** Python only. FastAPI is the door; RQ is the rail; modules in the worker are the workshop.

---

## Load-bearing decisions (why)

| Decision | Why |
| --- | --- |
| **Option B — Gemini script + forced aligner** | Whisper alone was a poor editor: its clocks drifted on long shows. Splitting “what was said” (Gemini / ears on listen clips, no times) from “when it was said” (Whisper-family forced align on the wav) kept the script readable and the cut times legal. Gemini clocks, if emitted, are discarded so the aligner remains the only razor. |
| **Vision weight zero on select** | Picture labels are expensive and late. Letting YOLO/Qwen choose or veto highlights would couple GPU vision into every cook and make the selector undebuggable. Semantic and chat suggest; the selector decides on packed transcript windows; vision only annotates windows already kept. |
| **Discovery is demand-driven, not cron** | A look that fires on a clock fills trays while yesterday’s publish five still sit on disk. Exhaustion of the published batch is the natural gate: one day’s clips exist at a time, sync and cadence stay simple, and the GPU is not wasted on inventory that cannot upload yet. |
| **Till never cooks** | ffmpeg, Whisper, and YOLO belong on the GPU machine. Merging them into uvicorn made the API untestable in CI and unsafe to put on a 4 GB VPS. Two processes and two stores (Postgres ledger, Redis rail) kept “file a job” separate from “cut a show.” |
| **`aigateway` is transport only** | A second brain in the gateway (model chooser, LiteLLM-as-platform) blurred who owned prompt, fallback, and signal policy. Providers keep domain rules; the gateway only authenticates, builds clients, and decodes JSON. |

---

## Contract (locked during the build)

These rules were not reopened while clearing a stage. SPEC still owns the live wording.

### Process split

```
you --door--> FastAPI --ticket--> Redis/RQ --workshop--> worker process
                  |                    |                      |
                  +--ledger: Postgres <-+-- worker writes -----+
                  |
                  +--window: SSE (progress)
```

- **API process** — ingest, orchestration, telemetry. Does not call ffmpeg.
- **Worker process** — probe, audio/transcript, landmarks, captions, render.
- **Postgres** — ledger. Status and `current_step` are two closed sets.
- **Redis** — RQ conveyor and SSE pub/sub. Not history.
- Do not merge the cook into `uvicorn`.

### Transcript authority (option B)

Whisper is a clapperboard, not the editor. Gemini (and the other script ears) own the words; the aligner owns the clocks. Burned-in full-length captions were a workshop proof of those clocks, not the shipped artefact.

```
audio.wav (16 kHz mono, ≤ 4 h)
  → listen/clip_*.flac (10 min slices) → Files API → script.json (words, no times)
  → aligner (Whisper-family forced align on the wav) → transcript.json
```

- Gemini must not emit caption clocks; if it does, throw them away.
- Do not `from_bytes` a whole show. Upload listen clips; delete the remote file after each clip.
- Do not “fix” Whisper text and keep Whisper’s old `start`/`end`.
- `workshop/transcript.py` is the transcript contract; `workshop/transcribe.py` stays off the happy path.
- Script credentials enter through `ScriptCredentials` at the composition root and `aigateway` — never ambient `os.environ` / `genai.Client` inside `script.py`.

### Concurrency

- Admission: at most **6** jobs waiting (three live, three VOD).
- Media worker: **1**. Whisper and ffmpeg never share the GPU across overlapping jobs.
- Browser: job-scoped Playwright + saved `storage_state` (default). On RackNerd, at most one Chromium, and only while that channel’s TikTok fallback is on.

### Persistence

- **Postgres:** one host on RackNerd; `clipfarm_gaming`, `clipfarm_crypto`, and `clipfarm_misc` are databases, not servers. Laptop Compose may still run a Postgres service for local proofs.
- **Redis:** one host on RackNerd. Gaming DB 1, crypto DB 0, misc DB 2.
- **Disk:** cook trays `render_{stream}_{jobId}/`; operator library under `CLIP_FARM_VIDEOS_DIR` (`source videos/`, `clips/successful/`, `clips/unsuccessful/`). Tray holds `decisions.json`, optional `chat.json`, and telemetry. try/finally + sweeper — not a DB transaction.
- **Split-brain:** RQ started + Postgres still `PENDING` means the worker failed to write the ledger. Fix the door; do not add a sync daemon as the first answer.
- Artefacts are many rows in `generated_clips`. Rewriting `Job` into a list of artefacts in the same step as the till or rail was deferred on purpose so Stage 2 doors stayed small.

### Telemetry

SSE only. Worker publishes progress; API subscribes and forwards. The UI does not own job state.

### Security / habits

- Validate JSON at the FastAPI door (Pydantic, strict).
- Allowlist local paths. Do not `ffmpeg` a client-invented path anywhere on disk.
- Subprocess argv for ffmpeg/ffprobe/yt-dlp/streamlink/auto-editor/cloudflared/Xvfb, with `env=safe_subprocess_env()`.
- YouTube yt-dlp goes through `workshop.ytdlp.for_youtube` (cookies + JS runtime when available).
- `config.env.load_env()` only at composition roots; secrets popped into frozen credential dataclasses; vendor HTTP only in `aigateway`.
- Gemini script and semantic text are untrusted. Aligner times stay untrusted until `transcript_from_words`.
- Cookies, upload tokens, and `storage_state` are secrets. Not in git.
- Single-tenant means the operator — allowlists still apply.

### Types and doors (as the journey named them)

| Thing | Kind | Job |
| --- | --- | --- |
| Job | Entity | Identity + status + `current_step` |
| Source | Value | `url` or path under media root |
| Probe / Script / Transcript | Fact | Measurement, words without clocks, then aligned clocks |
| Semantic / Chat / Vision signals | Evidence | Suggest moments; vision labels after select |
| Decision | Fact | Kept window: cells, score, chooser, reason |
| Generated clip | Entity | One path on disk; many per job |
| Listing / Sync / Cadence | Doors | Copy, handoff, then cron POST |
| OpenClaw / Operator MCP | Shell / Inspect | LINK·FILE·WATCH·QUERY; MCP reads only |
| Scoped credentials / `aigateway` | Config / Transport | Pop once; auth and HTTP only |

### Vision spine (Stages 4 / 4.5)

- YOLO (`ultralytics`) samples **2 FPS** inside kept windows only, after select.
- Qwen names at most **40** hits, ≥ **15 s** apart; the rest stay empty-labelled.
- Vision weight is zero on select. Labels feed the book and Stage 7, not the chooser.

### CI placement

GitHub Actions is not its own door. Push check = till + book against empty Postgres/Redis. Cook (ffmpeg, sample show, provider keys) and Stage 7 eval stay local proofs.

### Out of scope (unless a later stage named it)

Node, Fastify, BullMQ, Celery, multi-user, account rotation, fingerprint-evasion as a product, WebSocket, five Python containers, `users` table, LiteLLM-as-platform, LangChain, a second brain in `aigateway`, S3/R2 as the clip store, NFS, public Redis, one OpenRouter POST per YOLO frame, a second Postgres/Redis on RackNerd, Postgres/Redis in RackNerd Compose, Electron, a desktop window off `127.0.0.1`, and MCP/OpenClaw as an agent that admits, cooks, syncs, uploads, or confirms.

---

## Stage map

Clear stages in order. Do not steal a later stage’s doors into an earlier one.

| Stage | Goal | Hard boundary |
| --- | --- | --- |
| **1 — Media worker** | Local cook: probe → wav → script → align → simple burn-in proof | No FastAPI, Postgres, Playwright, or Docker |
| **2 — Orchestration** | Till + rail + ledger admit one job without cooking in the API | No Playwright, no Docker GPU |
| **3 — Full slice** | Compose stack; several ~1 min clips; one upload adapter from cook disk | No Tailscale/rsync/RackNerd; no multi-tenant |
| **4 — Signals** | Chat, semantic, selector decisions; vision labels after select | No discovery, eval harness, `aigateway`, or Qwen POST gate |
| **4.5 — Vision gate + gateway** | 40 / 15 s Qwen gate; `aigateway` transport-only | No listing, sync, or RackNerd layout |
| **5 — Discovery** | Candidates, seats, admission; demand-driven look; FR/INV/IMP governance | No listing, sync, RackNerd, or eval harness |
| **6 — Handoff, then UI** | Listing → sync → RackNerd layout → pywebview / OpenClaw | No host upload cron (that is 6.5); no cook on VPS |
| **6.5 — Upload cadence** | Host crontab posts through the existing upload door | No second upload API; no cook-side posting |
| **7 — Eval harness** | Fixture cook telemetry → cost ledger | No upload; no selector retune in the same run; not CI media+keys |

---

## Stage 1 — Media worker

**Goal:** A playable / captioned local proof from one media file.

**Out of stage:** FastAPI, Postgres, Playwright, Docker.

What this stage locked:

- Legal probe JSON only when required facts are present.
- 16 kHz mono wav, ≤ 4 h; 10-minute flac listen slices → Files API → script words with no clocks.
- Aligner stamps transcript clocks; `transcript_from_words` refuses `end > duration`.
- Simple burn-in proves aligned clocks; it is not the shipped artefact.
- Script credentials through `ScriptCredentials` + `aigateway`.

**Stop when:** media workshop doors above are green. Do not open the till here.

---

## Stage 2 — Orchestration

**Goal:** File a job end-to-end (till + rail + book) without cooking in the API process.

**Out of stage:** Playwright, Docker GPU.

What this stage locked:

- `Job` and `Source` types first (no HTTP), then FastAPI + Pydantic + RQ + SSE + Postgres.
- `POST` creates `PENDING`; API never sets `PROCESSING`.
- Worker concurrency **1**; queue depth ≤ **6**.
- Status and `current_step` stay two closed sets.
- Split-brain rule: worker writes the ledger when work starts.
- CI at the ledger slice brings empty Postgres; Redis joins when enqueue is real.
- Do not rewrite `Job` into a list of artefacts in the same step as the rail.

**Stop when:** one admitted job moves through the till without ffmpeg in uvicorn.

---

## Stage 3 — Full slice

**Goal:** Several non-overlapping ~1 min clips from one stream; one artefact can leave through the upload adapter from the cook disk.

**Out of stage:** Multi-tenant, account rotation, Redis cluster, `users` table, Node, Tailscale, rsync to RackNerd.

What this stage locked:

- Compose: API, worker, Redis, Postgres (GPU passthrough only when render needs it).
- `COMPLETED` with an empty artefact list is illegal once artefacts exist.
- Browser policy: job-scoped `storage_state` (default).

**Stop when:** several clips on disk and one can post from the cook disk. Handoff to RackNerd is later.

---

## Stage 4 — Signals

**Goal:** Selector decisions are ledger facts; vision only annotates kept windows.

**Out of stage:** Discovery, eval harness, `aigateway`, Qwen POST gate, Tailscale/rsync.

What this stage locked:

- Chat and semantic spines (passage + reason; semantic clocks discarded).
- Annotated script holds spines; none of them cut.
- Selector scores packed `legal_spans`; vision weight is zero.
- Decisions in Postgres and tray `decisions.json`.
- YOLO after select, 2 FPS, inside kept windows only.

**Stop when:** decisions are book facts and vision does not choose highlights.

---

## Stage 4.5 — Vision gate + AI gateway

**Goal:** Bound vision cost; quarantine vendor HTTP.

**Out of stage:** LiteLLM, model chooser in the gateway, listing, Tailscale, rsync, RackNerd layout.

What this stage locked:

- Qwen: ≤ 40 OpenRouter POSTs per job, ≥ 15 s apart; ungated hits empty-labelled.
- `aigateway`: authentication, SDK/client construction, HTTP transport, JSON extraction, response decoding only.
- Providers keep prompt, fallback, signal mapping, and domain policy.

**Stop when:** both proofs green. Do not steal Stage 6 handoff into this stage.

---

## Stage 5 — Discovery

**Goal:** Admit six seats (three live, three VOD) under taste and language rules; look only when the publish batch is exhausted.

**Out of stage:** Eval harness, listing, sync, RackNerd layout.

What this stage locked:

- At most two seats per platform in each kind; live by viewers; VOD by views per hour of age.
- Same show on two platforms cooks once; religious titles passed; English speech sample before full capture.
- Acquire caps and tray `source.*` reuse; loops over 8 h refused unless allowlisted.
- Two 48-hour clocks (search horizon vs shelf nights).
- Look starts when the five published clips are exhausted — not on a discovery cron.
- `tests/traceability.yml` and `tests/corpus/` are governance only; they do not change production behaviour.

**Stop when:** seats and governance hold. Do not open Stage 6 because discovery “feels underway.”

---

## Stage 6 — Handoff, then UI

**Goal:** Listing → sync → RackNerd layout, then the laptop search bar.

**Out of stage:** S3/R2/NFS, public Redis, second Postgres on the VPS, cook ffmpeg on RackNerd, cloud chat for the search bar, host upload cron (Stage 6.5), eval harness, posting loop inside the worker.

### Listing

- Each of the five that go up gets `listing.json` (title, description, hashtags) beside the mp4 before sync.
- Hashtags: channel allowlist + capped local topic tokens. No `aigateway`.
- Unsuccessful clips get no listing; missing listing blocks sync and upload.

### Transport / sync

- Cook stays local; batch (mp4 + listing) `rsync`'d to RackNerd; laptop copies deleted once landed.
- Upload refused until copy and listing exist.
- One day’s clips at a time; next look waits until that batch is exhausted.
- Discovery remains unscheduled.

### RackNerd layout

- Host systemd Postgres + Redis (one each); three named DBs / Redis indexes.
- Docker only for FastAPI and the upload worker.

### Desktop UI

- pywebview → `http://127.0.0.1` only.
- OpenClaw: LINK, FILE, WATCH, QUERY. Link/file wait for confirm. QUERY may consult MCP; MCP never acts.
- Search bar intents are deterministic (`resolve_operator_intent`); no LLM classifier.

**Stop when:** listing + sync + layout + UI are green. Host upload cron is **Stage 6.5**.

---

## Stage 6.5 — Upload cadence

**Goal:** Cron on the RackNerd host posts through the same upload door on the day’s clocks.

**Out of stage:** Cook-side posting; a second Postgres/Redis; a second upload API; eval harness.

What this stage locked:

- Five videos a day per channel for the first crontab (count lives in cron, not Python).
- YouTube / Instagram spaced clocks; TikTok Studio named clocks (five of six while the count is five).
- Each tick posts one clip already on the VPS tree with its `listing.json`.
- Zone is the host’s civil time.

**Stop when:** cron posts through the existing upload door on the locked clocks.

---

## Stage 7 — Eval harness (final)

**Goal:** Measure the cook on a fixed local fixture set; write the cost ledger.

**Out of stage:** CI that holds media + keys; prompt-ops product; a second farm.

What this stage locked:

- 5–10 real stream clips, local, not git.
- Ingest `script_telemetry.json`, `seam_telemetry.json`, `decisions.json`, and rates from `aigateway/QUOTAS.md`.
- Does not upload; does not retune the selector in the same run.
- Not grown from the Stage 5 replay corpus into auto-updating goldens.
- Operator MCP may read cost / harness reports; it does not run the harness.

**Stop when:** named fixtures + cost ledger prove the cook path. A cost row is not a clip.
