# Clip Farm Studio — spec

End state of this folder. Source of truth for system behaviour. The project overview lives in `README.md`. The historical build order (stage history and rationale) lives in `JOURNEY.md`. When this file and either of those disagree about system behaviour, this file wins.

One person. One channel per instance. Python only. Heavy clipping stays on the local machine. Studio Server, on RackNerd, hosts the door, the book, the rail, and the publishers.

---

## What it does

A stream goes in. An operator may submit it, or the studio may discover it. A stream is an http/https URL, or a file under the studio media root. The studio cuts that stream into several clips of about a minute and leaves each clip as a file you can play. Semantic and chat signals suggest which moments are worth cutting. The selector scores those against packed transcript windows and keeps at most five. After select, YOLO samples only those kept spans so the annotated script can name what the picture showed; that is a label for the book and for eval. Vision does not choose a highlight, approve semantic, veto a kept window, or re-rank the cut list. ffmpeg cuts on the selected spans. A hook banner is burned for the opening seconds. Gemini then watches each clip and may nudge the ends so the frame does not crop a subject and the clip does not start or end awkwardly. The nudge still lands on a word boundary. Those later paints do not rewrite the word clocks.

A job is finished when those files exist. A discovered look cooks three live sources and three VODs. A cook may cut up to five clips per stream; **at most one clip per stream may be uploaded**. From each stream only the highest-scoring clip enters the shelf ranking. Those winners, plus any five that waited from the day before (also one per stream), are ranked by score. The ten highest stay. The first five go up that day into the laptop **successful** library (and sync when Stage 6 exists). The other five stay one night only when they were cooked today. A clip that already waited, and is not in the next day's five, is discarded into the laptop **unsuccessful** library for operator review. Extra clips from a stream that already has a winner follow that unsuccessful path; they do not upload and they do not sync. Unsuccessful clips stay on the laptop for **three days**, then are deleted from disk. Successful clips stay in the successful library until a message records that YouTube, Instagram, and TikTok are all `uploaded`. The laptop library root is `clip farm videos` (`CLIP_FARM_VIDEOS_DIR` when set): `source videos/`, `clips/successful/`, `clips/unsuccessful/`. The search horizon and the shelf wait are two clocks that both span 48 hours: the search will not look further back than that, and a stream-winner waits at most one night on the shelf. Changing one does not change the other. The unsuccessful review hold is a separate **three-day** clock on the laptop only. Posting a clip to YouTube, Instagram, or TikTok is a later step on a file that went up, through that platform's approved API. A missing upload does not erase the successful copy, and a clip that was never cut cannot be posted. The object is not to beat human clipper. It's to be good enough and utilise ai scale.

---

## Architecture

Evidence flows forward only. Semantic and chat run after align and before select. Vision runs after select on the kept windows only. None of them cut. The selector is the only decision maker on the clip path. Upload is a later door on a file that already exists.

```mermaid
flowchart TB
    Acquire --> Probe
    Probe --> Transcript
    Transcript --> Semantic
    Transcript --> Chat
    Transcript --> Vision
    Semantic --> Signals
    Chat --> Signals
    Vision --> Signals
    Signals --> Selector
    Selector --> Decisions
    Decisions --> Clips
    Clips --> Framing
    Framing --> Sync
    Sync --> Uploads
```

**Transcript** is script words plus aligner clocks. **Signals** is the annotated script: three spines on one clock. **Clips** are ffmpeg artefacts after select and cut. **Sync** copies those files to the disk the upload worker may read. **Uploads** do not run inside the cook; `POST /jobs/{id}/clips/{clipId}/upload` starts that step, and only after sync.

---

## Doors

| Door                                    | Request                                                                | Result                                                                                                                               |
| --------------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /health`                           | —                                                                      | The API process is up.                                                                                                               |
| `POST /jobs`                            | `{ "sourceType": "path", "path" }` or `{ "sourceType": "url", "url" }` | `{ "id" }` immediately. The body is rejected before a row exists when the path escapes the media root, or the URL is not http/https. |
| `GET /jobs/{id}`                        | —                                                                      | The same HTML the SSE stream would have swapped in for this row. Unknown id is 404.                                                  |
| `GET /jobs/{id}/events`                 | —                                                                      | SSE. Progress, then a terminal event.                                                                                                |
| `GET /watch/events`                     | `ids` query: comma-separated job ids in paint order                    | One SSE for a frozen bare-watch board. Each `message` is that job's tagged card. Ends when every listed job is terminal. Unknown id is 404. Empty `ids` is 400. |
| `POST /jobs/{id}/clips/{clipId}/upload` | `{ "platform": "youtube" \| "instagram" \| "tiktok" }`                 | Starts an upload of that one file. Returns the clip's upload record. Does not cut anything.                                          |

Extra fields on a body are rejected. The API process never calls ffmpeg, ffprobe, auto-editor, Gemini, YOLO, the aligner, Playwright, or a platform upload API. The till must **not** load `aigateway` (CR-003). OpenClaw QUERY uses an injected **local** Qwen client (`local_qwen` / laptop Ollama) from `door/search_policy.py`. Cook vision still uses OpenRouter Qwen3-VL via `aigateway` on the cook worker — not in the API process.

**Admission.** At most 5 jobs waiting. The media worker runs one job at a time. Whisper and ffmpeg do not overlap. One upload runs at a time, and it does not overlap a cut on the same machine.

---

## Records

### Job

Identity, source, `PENDING | PROCESSING | COMPLETED | FAILED`, and `current_step`.

The step is its own closed set: `probe`, `extract`, `script`, `align`, `signals`, `select`, `cut`, `frame`, and later `upload` only while an upload is the active work. Status and step stay two fields.

| Status       | Step     | Clips                     | Error     |
| ------------ | -------- | ------------------------- | --------- |
| `PENDING`    | none     | none                      | none      |
| `PROCESSING` | one step | —                         | none      |
| `COMPLETED`  | —        | at least one clip on disk | none      |
| `FAILED`     | —        | —                         | non-empty |

A completed job with an empty clip list cannot be stored.

### Source

`path` or `url`. A path resolves under the media root. A URL is http or https and has a host.

### Probe

A measurement, not a signal. The probe label holds width, height, sample aspect, display aspect, frame rate, time base, duration, and audio or null. A missing required fact is not a probe. Duration and the other facts validate transcripts and clip boundaries. A probe never suggests a moment.

### Script

The words LLM returned for the whole stream. No clocks. A clock in that reply is discarded.

### Transcript

Those words with a start and an end from the aligner. The studio is English: the aligner detects language on the first 30 seconds of the wav, fails the job when that is not `en`, and aligns with `language="en"` on `distil-large-v3`. `workshop/transcribe.py`, off the happy path, uses the same English-only model. A word that ends after the probe duration is illegal. The transcript is the only source of legal word boundaries and of cut times.

Seam duplicates are removed by absolute time, not by matching text. A slice's start on the full wav is `index * (slice length − overlap)`, taken from the slice index. A word's absolute start is that slice start plus its offset inside the slice. A word whose absolute span already lies inside the previous slice is the duplicate and is dropped. The earlier tile keeps that span. The text is telemetry only: a matching word is a clean drop; a mismatched word is still dropped, counted, and written to `seam_telemetry.json` for eval. A mismatch does not move the boundary, does not merge by spelling, and does not fail the align. The align logs a warning with the mismatch count. Stage 7 reads that file; it is not a job status.

### Signal

Evidence that a moment may be worth clipping. A signal is not a clip, and it is not a cut time. Signals suggest moments. Three kinds exist. The semantic signal is required. Chat may be absent. Vision may be absent. The selector scores semantic and chat only (vision weight is zero). Vision signals are written after select for the annotated script and for Stage 7. They are not a check that semantic was right.

**Chat heatmap.** Derived from replay chat. Sources are a YouTube chat replay, a TwitchDownloader export, or a Kick chat replay, read from a `chat.json` sidecar in the job tray (preferred) or beside the media file. The record is activity peaks and candidate moments. A peak names a time of heavy chat and a strength. It does not name a word, a start, or an end. That strength is the chat cell in the selector's matrix. It is not the selector's policy weight. When no chat source exists, this signal is absent. A missing heatmap does not fail the job. A chat export that cannot be read fails that signal only.

**Semantic provider.** A provider that derives meaning-based signals from a transcript. The implementation may use an LLM, a local model, embeddings, rules, a classifier, or another technique. The studio depends on the signal, not on the implementation. A signal may name a passage, a story, a reaction, a claim, a joke, or another moment likely to work as a clip. Each suggestion is the spoken text plus a short **reason** (why that passage works as a clip) and an optional score. The reason is evidence for the book and for Stage 7; it is not a cut time. The provider does not produce cut times. A time in that reply is discarded.

**Vision detections.** Post-select labels only. After select keeps at most five windows, YOLO samples those spans at 2 frames per second and owns each hit's timestamp. Each sample is one ffmpeg seek. There is no frame cap *inside* a kept window; there is no full-file scan. The PyPI project named `yolo` is an unrelated AWS tool and is not this detector. Sampling does not overlap Whisper or ffmpeg. Every detection is one event: that timestamp and what the detector saw. Vision does not decide whether a selected span deserved to be kept.

Qwen3-VL (`qwen/qwen3-vl-8b-instruct`) names a **subset** of those hits. OpenRouter is not one POST per YOLO hit. The vision provider owns this gate (domain policy, not `aigateway`; journey **Stage 4.5**): at most **40** Qwen POSTs per job, chosen from the YOLO log, spread across that log, and at least **15 seconds** apart. A hit that is not chosen keeps the YOLO clock and an empty label.

Qwen reads the chosen frames and names what the picture shows. A time in the Qwen reply is discarded. The event keeps the YOLO timestamp. The event does not name a word, a start, or an end. When no detections were produced, this signal is absent and the job continues. When Qwen cannot name a frame (busy, bad JSON, or a missing `OPENROUTER` key), that hit still keeps the YOLO clock and an empty label. One failed OpenRouter POST does not blank the other frames. A vision failure leaves the cut list unchanged. An empty or disagreeing vision label does not drop a clip.

**Annotated script.** The master timeline. It lays the transcript, the chat peaks that exist, and the post-select vision labels that exist on one clock. Semantic and chat feed the selector. Vision is recorded after select. It is not a clip, not a cut list, and not a verdict on semantic.

**Preferred models.** These are the models the studio reaches for. Another model may emit the same signal. The signal shape does not change.

| Signal | Preferred model | Call |
| --- | --- | --- |
| Semantic | `gemini-3.1-flash-lite` | Gemini Batch API. A `FAILED_PRECONDITION` on that create asks the same model once through generateContent |
| Chat logs | `deepseek-flash` | DeepSeek batch. Fallback `gemini-2.5-flash-lite` on the Gemini Batch API |
| Vision (after select) | YOLO for the timestamp, Qwen3-VL (`qwen/qwen3-vl-8b-instruct`) for the reading | OpenRouter chat completions, at most 40 POSTs per job, ≥ 15 s apart, spread across the YOLO log. YOLO runs locally at 2 FPS inside kept windows only |

Semantic and chat use a batch. A batch create that answers `FAILED_PRECONDITION` is asked once through generateContent on the same model. The instruction and the body stay the same. Vision names the **gated** YOLO frames through OpenRouter, one chat completion at a time, then stitches the replies into the same JSONL shape the event parser already reads. Ungated hits stay in that JSONL with an empty name. A failed line is an empty name, not a failed job. Those calls do not cut, do not set a weight, and do not run in their own process. A clock in a semantic reply is still discarded. A chat peak is still a time and a strength. A vision event still keeps the YOLO timestamp, and a time in the Qwen reply is discarded. Keys for these calls (`OPENROUTER`, `GEMINI_API_KEY`, `DEEPSEEK` / `DEEPSEEK_API_KEY`) live in that instance's config (never in git), are popped from `os.environ` once at the composition root into narrow credential dataclasses (`SemanticCredentials`, `ChatCredentials`, `VisionCredentials`), and are passed to each provider, which calls `aigateway`. The word script and the framing nudge are not these three calls; they still use the same gateway.

Gemini is the preferred caller for the word script and the semantic signals. When Gemini answers that it is busy, that same job goes to DeepSeek. The word script uses DeepSeek speech-to-text, because the input is audio. Semantic passages use `deepseek-flash`, because the input is text. Chat logs prefer `deepseek-flash` first. When DeepSeek answers that it is busy, chat logs go to `gemini-2.5-flash-lite`. A clock in a DeepSeek reply is discarded the same way. Vision stays YOLO and Qwen3-VL.

**Prompt cache.** Every LLM call puts the shared instruction first and the changing material after it: one listen clip, one chat log, one transcript, or the frames for one moment. That prefix is what the provider can cache. Gemini 2.5 can take an explicit cache once the shared prefix reaches 2,048 tokens. Below that, the same order is what implicit caching uses. A shared prefix at or above the model's minimum is created once for the job and referenced by the later calls. DeepSeek text calls and Qwen3-VL use that same prefix order. DeepSeek speech-to-text has no instruction to cache. A cache expires. A miss still runs the request. The cache is not the ledger.

### Selection

The selector scores legal windows. It does not special-case chat or semantic. It does not pack those windows. Packing is already done from the transcript (`legal_spans`): 50 to 75 seconds, word boundaries, inside the probe duration. Vision weight is zero: a vision hit never changes which windows are kept.

Each packed span is a row of one matrix. Each column is one signal kind, in a fixed order. A cell is the strongest overlapping signal of that kind. A signal that does not overlap the span, or is absent, is 0. A chat peak contributes its strength. A semantic passage that overlaps and carries no strength of its own contributes 1.

A weight vector, one weight per column, is the selector's policy. The studio sets it. A provider does not set the weight of its own column. The score of a moment is that row's dot product with the weight vector. One multiply scores the clock: the matrix times the weight vector.

Adding a signal adds a column and a weight. The multiply stays the same. A missing heatmap or a missing vision log is a column of zeros, and the job still scores.

A higher score is preferred. Signals may disagree. A single strong column can outrank several weak ones. The score never overrides transcript legality, probe duration, the non-overlap rule, or the clip duration rule.

A provider is not a decision maker. Along the clip path the handoff is one-way:

```
chat provider        → signal
semantic provider    → signal
vision provider      → signal
selector             → decision
clip                 → artefact
```

The chat provider, the semantic provider, and the vision provider emit evidence. The selector is the only component that decides which legal spans become clips. The clip is the artefact that decision produced. No signal provider writes a span, a start, an end, or a file. A framing review may move the ends of a clip that already exists. It may not choose a new highlight.

### Decision

Why a packed span was kept. It stores the span, the matrix cells, the weighted score, the chooser (`selector` or `even`), and the **reason** from the strongest overlapping semantic passage when one exists. The worker writes decisions to Postgres and to `decisions.json` in the job tray so Stage 7 can show score and reason next to each kept window. An even fill may have an empty reason.

### Clip

One artefact of one job. It stores the inclusive word span, `start_seconds`, `end_seconds`, the passage text, and the path of the mp4. `end_seconds > start_seconds`. Both ends sit on word boundaries from the transcript. Those clocks are source times. The playable duration matches `end_seconds - start_seconds`. The file is under `render_{stream}_{jobId}/clips/` when the stream name is known, otherwise `render_{jobId}/clips/`.

### Upload

One attempt to post one clip to one platform. It stores the platform, `not_requested | uploading | uploaded | failed`, an error when failed, and the public URL when the platform shows one. A clip may have one upload record per platform. The job's `COMPLETED` state does not read this record.

### Cost ledger row

One billed call (or one ear) from an eval run or a cook that emitted telemetry. It stores fixture or job id, provider identity, model, billed units, estimated cost, and wall time. It is not a signal, not a decision, and not a clip. Unknown units stay unknown; they are not stored as zero.

### Stores

Postgres is the book: `source_videos`, `discovery_candidates`, `jobs`, `signals`, `decisions`, `generated_clips`, `uploads`, and the eval **cost ledger**. After a cook, the worker writes the signals and the selector decisions for that job. Redis is the rail and the live SSE shouts. Redis is not the list of clips, signals, decisions, or costs. The worker writes the book. The API inserts `PENDING` and never sets `PROCESSING`. The cost ledger is written by the eval harness and the worker's telemetry, not by the till. Operator MCP (`operator_mcp`, `query/`, `ledger/inspect.py`) **reads** those tables through SELECT-only inspect functions. It does not write them. It does not subscribe to Redis. A missing SSE event is not a ledger fact.

---

## Agent confinement

Providers produce facts or evidence.

Providers do not create jobs, clips, files, uploads, or cut times unless explicitly responsible for that artefact.

Evidence flows forward only:

```
discovery candidate → admission
signal              → selector
clip                → upload
```

A provider may not perform the responsibility of a later stage.

The studio prefers explicit handoffs between evidence, decisions, artefacts, and actions. The clip-path handoff above is one case of this rule. Discovery emits a candidate and does not admit it. The chat provider, the semantic provider, and the vision provider emit signals and do not select a span or write a file. The upload provider posts a clip it was already given. Acquisition produces the local media file and does not probe, transcribe, or cut.

---

## Provider identity and capabilities

Every provider operates under an identity.

Identity and responsibility are separate concepts. A provider's identity answers who produced evidence or performed an action.

A provider receives only the capabilities required for its responsibility.

| Provider           | Responsibility                       |
| ------------------ | ------------------------------------ |
| Discovery provider | Create candidates.                   |
| Chat provider      | Emit chat signals.                   |
| Semantic provider  | Emit semantic signals.               |
| Vision provider    | Emit vision signals.                 |
| Selector           | Create clip decisions.               |
| Upload provider    | Perform an upload already requested. |

A provider may not perform the responsibility of another provider.

Capabilities are narrow, temporary, and purpose-specific. A provider does not receive broad authority over the studio. A provider should receive the smallest capability required to complete one action.

Examples: admit candidate, emit signal, create clip decision, upload clip, send clip to the VPS.

A provider is not trusted because it has an identity. A provider is trusted only for the capability granted to it.

A path or `file://` URL typed in the search bar is granted one capability, by the runtime, for that one file: send that clip to the VPS. OpenClaw does not infer that grant from a model. `resolve_operator_intent` names FILE; `grant_file_sync` mints the grant; the operator still confirms. That send is the sync door. The grant ends when the send ends. The bar does not admit a job, discover a source, cook, publish, or touch any other path.

The studio runtime grants capabilities. Providers are not self-authorising. A provider receives capabilities from the studio for one operation only.

### Scoped credentials (no ambient authority)

Provider modules do not read `os.environ` or call `config.env.load_env()`. There is no single global `AppConfig` or `Settings` object passed through the codebase.

- **Narrow frozen dataclasses (`config/credentials.py`):** Each provider responsibility has its own immutable credential type:
  - `ScriptCredentials` (`workers_ai_token`, `cloudflare_account_id`, `assemblyai_api_key`, `gemini_api_key`, `deepseek_api_key`)
  - `SemanticCredentials` (`gemini_api_key`, `deepseek_api_key`)
  - `ChatCredentials` (`deepseek_api_key`, `gemini_api_key`)
  - `VisionCredentials` (`openrouter_api_key`)
  - `FramingCredentials` (`gemini_api_key`)
  - `YouTubeCredentials` (`refresh_token`, `client_file`)
  - `InstagramCredentials` (`access_token`, `user_id`)
  - `TikTokCredentials` (`session_dir`)
- **No secret leakage in logs:** Every secret field uses `field(repr=False)` so `repr(creds)` never prints keys or tokens into logs or tracebacks.
- **No empty-object trap:** Multi-key credentials (`ScriptCredentials`, `SemanticCredentials`, `ChatCredentials`) enforce a `__post_init__` check that raises `ValueError` if every key is `None` or blank.
- **One-shot extraction at the composition root (`config/loader.py`):** `config.env.load_env()` runs only at startup in `workshop/__main__.py` (CLI) or `rail/__main__.py` (worker). The loader extracts each secret with `os.environ.pop(...)` so secrets are removed from the global process environment before any provider or third-party SDK executes, raising `CredentialError` naming the missing variable when a required secret is absent or empty.
- **Stage 4.5** is two proofs. Do not start this slice in Stage 1. Discovery may already be open; Stage 5 is not done until both are green, in this order. Listing, Transport / Sync, and the RackNerd layout are **Stage 6**, not this slice.

  1. **Qwen POST gate** (`workshop/vision.py`, vision provider policy). YOLO samples kept windows at 2 frames per second after select. OpenRouter is not one POST per hit. At most **40** Qwen POSTs per job, chosen from the YOLO log, **spread** across that log, and at least **15 seconds** apart. A hit that is not chosen keeps the YOLO clock and an empty label. Tests fail while every detection still POSTs. `aigateway` does not pick which frames to name.

  2. **`aigateway`.** Workshop modules (script, semantic, chat, vision, framing) do not construct vendor HTTP/SDK clients (`genai.Client`, OpenRouter, DeepSeek, AssemblyAI, Workers AI). They call this package with the route, the model, the payload, and the scoped credential. It is the only importer of those SDKs. It does not read `os.environ`. YOLO stays local. YouTube, Graph, and TikTok stay on their publishers. Ownership is the next two paragraphs.

- **Stage 6** starts after Discovery. The Jinja page, the pywebview window, and OpenClaw (`resolve_operator_intent`, QUERY via operator MCP) stay in this stage and do not start until these three proofs are green, in this order:

  1. **Listing (description + hashtags).** After shelf ranking names the five that go up, and before those files sync, each of those five gets a `listing.json` beside the mp4 in the successful library. The listing holds a short **title**, a **description** body, and a **hashtag** list for this channel. Title is a trimmed hook from the clip text (and the decision reason when one exists). **Description (CR-002):** for each successful clip (hard cap **5** Qwen calls per batch), an injected **local** Qwen Instruct client may rewrite the description from the raw transcript plus the selector `decision_reason` (`enable_thinking=False`, `temperature=0.3`, `max_tokens=80`, per-clip timeout **15s**). Output is sanitized to 1–2 plain sentences under 220 characters (strip markdown, hashtags, emojis, line breaks, wrapping quotes, meta-openers). On timeout, connection error, or empty/unusable output, fall back to the spoken passage plus the fixed channel footer and record `fallback_used: true` — never fail the batch or block `listing.json` / sync. Listing does **not** call `aigateway`; the client is injected (no weights loaded inside `listing/`). Hashtags stay 100% local: channel allowlist (`STUDIO_CHANNEL`: gaming / crypto / misc) plus capped topic tokens mined from spoken text (tokenize, drop stopwords, first-seen order), still intersected with the allowlist; stored without `#`. The door does not invent tags outside the allowlist and does not write listings (or invoke Qwen) for unsuccessful clips. A missing listing refuses that clip's sync and that clip's upload. Platform character limits are applied when the publisher packs the fields, not by deleting the listing.

  2. **Transport / Sync.** Cook RQ worker stays on the GPU box. Discovery seats three live and three VOD. After those cooks are scored, at most one clip per stream enters the shelf; the ten highest of those stay. The sync door sends the first five **and each clip's `listing.json`** (`rsync`, argument list, `env=safe_subprocess_env()`). The laptop copies of those five (mp4 + listing) are deleted once they have landed. The other five, when they were cooked today, stay for the next day. A clip that already waited and is not in the next day's five is removed. A second clip from the same stream does not sync and does not upload. Upload of a clip is refused while its copy or its listing is missing. Discovery is not on a clock. Sync does not recut, does not rewrite listing copy, and is not S3, R2, or NFS. The GPU box reaches host Redis and Postgres over **Tailscale** (SSH tunnel only when Tailscale is down). Those daemons bind to the overlay, not to a public `0.0.0.0`.

  3. **RackNerd layout** (4 vCPU / 4 GB). One host systemd Postgres, one host systemd Redis. Gaming is `clipfarm_gaming` and Redis DB 1. Crypto is `clipfarm_crypto` and Redis DB 0. Misc is `clipfarm_misc` and Redis DB 2. Docker on that box is FastAPI and the upload worker only. Postgres and Redis are not in RackNerd Compose. Stage 3 Compose on the laptop may still run them as service containers. At most one Playwright Chromium on the VPS, and only while that channel's fallback is on. A second Postgres or Redis process is out of scope. The host **upload crontab** is **Stage 6.5**, not this proof.

- **Stage 6.5 — Upload cadence** starts after Stage 6 (listing, sync, RackNerd layout, UI) is green. The clock is **cron on the RackNerd host**, not a loop in the upload worker and not a second Docker Postgres/Redis. Each tick calls the **same** upload door (`POST /jobs/{id}/clips/{clipId}/upload`) for **one** clip that is already on the VPS tree with its `listing.json`. For now each channel publishes five videos in a 24-hour period; that count lives in the crontab, not a Python constant. YouTube and Instagram clocks are spread evenly (4 hours 48 minutes apart while the count is five). TikTok Studio uses named clocks 09:30, 12:00, 15:30, 18:00, 20:00, and 23:00 — five of those six while the count is five; which named clock waits is an operator choice in the crontab. The zone is the host's civil time. A missing copy, listing, or credential fails that upload. A finished cook does not post. Do not steal this cron into Stage 6 layout day one. Do not steal the Stage 7 eval harness into this slice.

The gateway owns **only** authentication, SDK/client construction, HTTP transport, JSON extraction, and response decoding. Decoding stops at vendor-shaped text, bytes, JSON body, finish reason, and usage fields when the reply has them. It owns nothing else.

Providers still own the prompt, fallback logic, signal mapping, and domain policy: the four-ear chain, busy fallback, discarded clocks, heatmap, the Qwen 40 / 15 s gate, selector weights, and whether a nudge is legal.

**Mental model.** A switchboard. **Analogy.** One front desk with the vendor phone book; the script room still writes the letter. **Pattern:** facade. **When good:** many vendors, one place keys and HTTP live. **When bad:** the file starts choosing models, writing prompts, mapping signals, or scoring clips. **Tradeoff:** one extra hop. You gain a single constructor for billed HTTP. You lose dropping `genai.Client` next to the prompt in `workshop/script.py`.

---

## Selection and cut rules

The selector reads packed legal spans and the signals that exist.

A legal clip is 50 to 75 seconds inclusive, inside the probe duration, and on word boundaries. Those windows are packed from the transcript before the score. The clip start is the first word's start in that window. The clip end is the last word's end. A window that cannot land in that range is never a row.

A signal that overlaps a packed window fills that window's cell for its kind. Semantic mapping has already placed passages on transcript words. Chat peaks and vision events keep the clocks those providers own. The selector does not widen a signal into a new span.

Overlapping legal windows are not both kept. The higher score stays. A tie keeps the earlier start. Rank never keeps two overlapping spans. At most five legal clips are kept, highest score first. Fewer than five is still a completed job when at least one file exists. Zero legal clips is a failed job, not a completed job with nothing in it. When the job has no signals, the same packed windows are taken in even spacing, at most five. When signals exist but none overlap any packed window, every score is 0 and the same even spacing is used.

ffmpeg cuts the source media on those word times. One mp4 per clip. The cut is a plain seek. It does not restack the frame.

On the clip file, not the source, ffmpeg `drawtext` burns a bold hook: the first sentence of the highlight script, for the first three seconds of playback, at the top. Source word clocks are not rewritten. A failed hook pass leaves the file from the cut. Centered word captions and auto-editor silence cuts are not on this path. The hook banner is not kinetic captions.

Gemini then watches each clip. It may move the start or the end so the frame does not crop a subject and the clip does not begin or end awkwardly. The moved span must stay on word boundaries, inside 50 to 75 seconds, inside the probe duration, and clear of the other clips. ffmpeg recuts that one file, then the same hook pass. A nudge that fails those rules leaves the original span and the original file.

---

## Source acquisition

Source acquisition occurs before probe.

The purpose of acquisition is to produce a local media file suitable for the workshop.

Acquisition is separate from discovery. Discovery finds a source. Acquisition obtains the media.

The studio prefers legal, openly available acquisition mechanisms appropriate to the source type. Examples:

- Streamlink for live streams.
- yt-dlp for supported video-on-demand sources and for YouTube live.
- A file already present under the media root.

YouTube sample, live probe, and acquire calls go through `workshop.ytdlp.for_youtube`: a Netscape cookie jar when present (`YOUTUBE_COOKIES_FILE`, or `CLIP_FARM_CONFIG_DIR` / `.upload-config` → `youtube-cookies.txt`), plus `--js-runtimes` when `deno` or `node` is on `PATH` so yt-dlp can solve player challenges. A missing jar means anonymous yt-dlp. A missing JS runtime means the default extractor behaviour. Chrome DPAPI / app-bound cookies are not pulled automatically on Windows; the operator exports the jar. The cookie jar is a secret and is not in git. `yt-dlp-ejs` ships with the studio's Python deps so the challenge solver components are available.

The workshop depends on a local media file. It does not depend on a particular acquisition tool.

Acquisition tasks operate on a human-like request cadence to prevent IP bans, shadowbans, or rate limits from external platforms.

Replacing one acquisition implementation with another does not change the source model, probe model, transcript model, signal model, selection rules, clip model, or upload model.

---

## Workshop order

One worker process, in this order, for one job:

1. **Acquire** the source into the job tray.
    - A local path is used directly.
    - Before a full capture, a short sample (under a minute) is checked for English speech. A non-English sample fails the job before the hour is spent, so a spare of that kind can take the seat.
    - A finished video is acquired through yt-dlp and cut to the first 1 hour 30.
    - A Twitch live channel is acquired through Streamlink. Streamlink is asked for a playable stream first. Only a playable URL starts the recording, and that recording is one hour. No playable stream fails the job before a file is written.
    - A Kick channel URL is acquired through yt-dlp for one hour (same live stop as YouTube). Kick VODs are not acquired.
    - A YouTube live URL is acquired through yt-dlp for one hour.
    - YouTube yt-dlp argv (sample, live probe, and acquire) attaches cookies and a JS runtime through `workshop.ytdlp.for_youtube` when those are available.
    - When the job tray already holds one finished `source.*` (not a `.part`), acquire returns that file and does not sample or download again. The 2-hour RQ fuse covers the whole cook; a second live hour would burn it.
    - Acquisition uses argument lists, not shell strings.
    - Fail the job when the source cannot be acquired. An ERROR line from yt-dlp is the failure reason when present.
2. **Probe.** Fail the job when a required fact is missing or the duration exceeds 4 hours.
3. **Extract** 16 kHz mono PCM wav. Fail when the probe has no audio.
4. **Slice** that wav into 10-minute FLAC listen clips. Windows follow the pcm that was written, not the probe label. A wav more than sixty seconds shorter than the probe fails as a truncated acquire. A 5-to-10-second overlap is applied between slices to prevent cutting spoken words in half. Align and cut then use that same pcm duration.
5. **Script.** Each listen clip is transcribed through the four-ear fallback chain in `workshop/script.py` (Workers AI, AssemblyAI, Gemini Files API, DeepSeek speech-to-text) using an injected `ScriptCredentials` instance—never ambient `os.environ` lookups. Each ear is a call to `aigateway`, not a client constructed in `script.py`. On Gemini, the instruction is the stable prefix and the clip is the part that changes so Gemini can cache the instruction; the remote file is deleted after each clip. Clocks in any reply are discarded. The tray keeps `script_telemetry.json`: which model heard each tile, which ear succeeded, which ears failed, API call counts, 429s, billed units when known, and estimated USD from `aigateway/quotas.py` / `aigateway/QUOTAS.md`. `fallback.txt` remains the human skipped-ear list.
6. **Align.** The aligner stamps clocks on those words against the wav, English only (`distil-large-v3`, `language="en"`). It fails when the first 30 seconds are not detected as `en`. It drops seam duplicates by the absolute offset rule in the transcript record. Text at the seam is telemetry only: mismatches are dropped, warned, and written to `seam_telemetry.json` for Stage 7. They never fail the align.
7. **Signals (select).** The semantic provider reads the transcript through the Gemini Batch API, preferred model `gemini-3.1-flash-lite`. When that create answers `FAILED_PRECONDITION`, the same model is asked once through generateContent, with the same instruction and the same transcript. It emits meaning-based signals (passage text, reason, optional score), with any clocks discarded. The chat provider reads a YouTube chat replay, a TwitchDownloader export, or a Kick chat replay from `chat.json` through DeepSeek, preferred model `deepseek-flash`, and builds a heatmap when that log exists. When DeepSeek is busy, that chat read goes to `gemini-2.5-flash-lite` on the Gemini Batch API. Those HTTP calls go through `aigateway`. Vision does not run in this step.
8. **Select** at most five legal clips. Score semantic and chat with the weight vector (vision weight is zero), then apply the selection and cut rules above. The transcript, not the signal, fixes each word span. Each kept decision carries the strongest overlapping semantic reason when one exists. After cut and frame, the tray gets `decisions.json` for Stage 7.
9. **Vision (label).** YOLO samples only the kept windows at 2 frames per second. Qwen3-VL (`qwen/qwen3-vl-8b-instruct`) names at most 40 of those hits, ≥ 15 s apart and spread across that log, through the gateway's OpenRouter route. A failed or empty vision pass leaves the cut list unchanged. Vision does not approve, veto, or re-rank selected spans. Sampling does not overlap Whisper or ffmpeg.
10. **Cut** one mp4 per legal clip into `render_{stream}_{jobId}/clips/` (or `render_{jobId}/clips/` when no stream name is known). ffmpeg seeks the source on word times. The hook banner then runs on that file.
11. **Frame.** Gemini reviews each clip through `aigateway` and may nudge its ends. A legal nudge is recut with the same hook pass. An illegal nudge leaves the file from step 10.

`workshop/transcribe.py` is not on this path. Landmarks, kinetic captions, centered word burns, and auto-editor are not on this path. The opening hook banner is a timed `drawtext` stamp, not a kinetic caption track.

The same order runs whether the operator submitted the source or discovery admitted it.

---

## Discovery and autonomy

Discovery is separate from clipping. A discovered source is not a job until it is admitted into the ledger.

### Discovery candidate

A provider finds candidate streams or videos from a supported platform and records one candidate:

- platform
- source URL
- title
- creator
- discovery time
- kind (`live` or `vod`)
- when the broadcast began or the video went up, when the platform declared one
- the language that platform declared, when it declared one
- optional metadata from that platform

A candidate is not a job, not a clip, and not an upload. Discovery workflow state is separate from job state. A candidate is never `PENDING`, `PROCESSING`, `COMPLETED`, or `FAILED`. Those four words belong only to a job. Finding one does not enqueue work and does not call ffmpeg. Discovery metadata is untrusted. Platform titles, creators, categories, tags, views, and other scraped fields are suggestions until admitted and must not create jobs by themselves.

### Evaluation

A candidate becomes a job only after evaluation. That evaluation is evidence about the whole stream: whether it is worth admitting. It may use the candidate's own fields and any source-level evidence the provider collected. Worthy means the viewer count is at least 50, the platform declared the language as English, and the title and creator are not religious programming unless the same text is clearly entertainment (comedy, reaction, podcast, and the like). The primary tag `en` counts, including a regional tag such as `en-US`. A missing declaration is not English. A title, a tag, or a creator name is not a language. A bare religious word in the title or creator name passes the row. Church services stay out of scope; entertainment framed around religion may stay. It does not choose clip spans, and it does not write a cut time. Moment signals, the chat heatmap, the semantic passages, and the vision detections, still run only inside a job. Vision sampling waits until the file has been acquired, and it does not overlap Whisper or ffmpeg.

### Admission

The studio promotes a selected candidate by inserting a `PENDING` job for that URL. Admission uses the same rules as `POST /jobs`: the URL must be http/https, and a seventh job waiting is not admitted. The waiting limit is six: three live and three VOD. The candidate row remains a candidate. The new job is the only thing the workshop runs.

A look seats up to three worthy live candidates and up to three worthy VODs. Live rows rank by concurrent viewers. VOD rows rank by views per hour of age, because a lifetime total only measures how long a video has been up. Twitch, YouTube, and Kick share the live seats. Twitch and YouTube share the VOD seats. Within each kind, one platform holds at most two seats. The third seat goes to another platform that cleared the floor, or stays empty. One channel takes at most one seat in the look. A second video from that channel stays worthy and is not a spare while that channel holds a seat. A show is one broadcast: the same kind, start clocks within six hours, and either matching titles (including a long title contained in a longer one) or the same creator across platforms. The busiest URL of that show takes a seat. The other URL stays worthy and is not a spare for that failure. A later look does not cook a show admitted inside the search horizon. A VOD longer than 8 hours is a 24/7 loop and is not a candidate unless its channel is on the tenancy's loop allowlist. A discovered cook that fails with a reason does not count as one of that kind. The worker then admits the next worthy spare of the same kind from the latest look under the same show and platform-cap rules, while that kind still has fewer than three completed cooks and a waiting seat is free. A live failure is not replaced by a VOD, and a VOD failure is not replaced by a live stream. A job that was not discovered is not replaced. A kind that already has three completed cooks is not topped up.

### Autonomous operation

Discovery is not scheduled. A look starts when the five clips that went up that day are exhausted: none of those files remains on the laptop, and none remains on RackNerd. The five that are waiting for tomorrow stay on the laptop and are not that batch. While any of the five that went up is still on either disk, discovery does not look. An archive longer than eight hours is a loop refuse on the candidate path; it is not a look clock.

`discovery.loop.run_discovery` is kept in the tree for a future scheduled look (cron or an exhaustion watcher calling it with a poll). It is not the current ops path. Today's look is `python -m discovery once`, which asks the lists once and exits without going through that gate.

- One look asks Twitch Helix, the YouTube Data API, and Kick for English. `python -m discovery once` runs that look and exits. It does not sleep, and it does not arrange another look. `python -m discovery` does not look. The look includes each platform's live list and, where the API has one, new VODs since the previous look. `STUDIO_CHANNEL` names the instance (`misc` on this laptop). The tenancy may name Twitch game ids (`DISCOVERY_TWITCH_GAMES`), Kick category ids (`DISCOVERY_KICK_CATEGORIES`), YouTube category ids (`DISCOVERY_YOUTUBE_CATEGORIES`), and channels whose long VODs stay (`DISCOVERY_LOOP_ALLOW`). Those lists are not secrets. Misc defaults are non-gaming only: Twitch Just Chatting `509658` with no top-game fill, Kick Just Chatting `15`, YouTube Entertainment / Comedy / People & Blogs (`24`, `23`, `22`). `STUDIO_CHANNEL=gaming` restores Just Chatting plus top Helix games and YouTube Gaming `20`. An empty Twitch or Kick list asks every live row on that platform and turns off the Twitch top-game fill. A named Twitch list is used as written. Admission takes up to three live and up to three VOD under the platform cap. A video already on the book does not fill one of those seats. The VOD list is followed until five new videos are found, or the list ends, so a failed cook of that kind still has a spare. That search never reaches further back than the 48-hour search horizon. The first look uses the whole horizon. The shelf's two nights are a separate clock. Kick's public API has no VOD list, so Kick stays live only. Twitch is asked with `language=en` on both lists. YouTube search is asked with `relevanceLanguage=en`, and the evidence is the video's `defaultAudioLanguage`. Kick is asked with `language_code=en`, and the evidence is the livestream's `language_code`.
- Source-level evaluation attaches evidence to those candidates. It does not admit them.
- Admission promotes candidates into jobs, within the waiting-job limit. Admission is that decision. A discovery provider is not.
- Each job runs the workshop order above. The clipping path does not change because the source was discovered.
- Legal clips are generated.
- Uploads are requested on the RackNerd cron. For now each channel publishes five videos in a 24-hour period. Gaming, crypto, and misc are the three channels, so a day is fifteen clip files while that count holds. The count can change, and the day's batch is whatever that count is. **At most one uploaded clip per stream** (highest score from that cook). A finished cook does not post. An automatic request uses the same upload door and the same publisher for that platform. It still requires the clip file to exist on the RackNerd tree. A missing credential fails that upload. It does not open a browser. The clocks and the 48-hour shelf are in **Cadence** and **Retention** under Upload. `arrange_shelf` ranks the pool under that one-per-stream rule. It does not upload and it does not delete a file.

### Providers

A provider is one responsibility, not a separate API process, and not a decision maker. Discovery emits candidates. The chat provider, the semantic provider, and the vision provider emit signals. The upload provider posts a file it was already told to post. None of them chooses a clip. The selector decides clip spans. Admission decides which candidate becomes a job. One media worker still cuts one job at a time. Discovery does not overlap a cut, and it does not use the GPU. Vision sampling does not use the GPU while Whisper or ffmpeg holds it.

A discovery provider owns its own platform client. Discovery reads three live lists: Twitch Helix, the YouTube Data API, and Kick's public livestream API. It also reads popular VODs from the APIs that publish them. Each list is asked for English, and the language on the row is what evaluation reads. Twitch asks the tenancy's game ids for live rows and for those categories' most-viewed English archives. Misc (this instance) defaults to Just Chatting only, with no top-game fill. `STUDIO_CHANNEL=gaming` restores Just Chatting plus the day's top Helix games. With no Twitch game named, live asks every English stream and VOD archives fall back to the current top category. Kick asks the tenancy's categories (default Just Chatting). YouTube misc defaults are Entertainment / Comedy / People & Blogs; gaming restores Gaming. Helix has no 48-hour period, so the request uses the week and the client drops one published before the previous look, and never further back than the search horizon. An archive longer than 8 hours is dropped unless its channel is allowlisted. It skips a URL already on the book and keeps paging until five new archives are found or the list ends. YouTube asks for completed broadcasts in the tenancy's categories since the previous look, at most the search horizon, ordered by view count, biased to English, skips a video already on the book or a loop past 8 hours, and keeps paging until five new videos are found or the list ends. It keeps the audio language and the published clock on the video. Admission then keeps up to three live and up to three VOD under the platform cap. Kick is not asked for VODs. `aigateway` stays the switchboard for billed model calls. None of those lists gains a route there.

---

## Where it runs

Gaming, crypto, and misc are three copies of the same program. Each copy has its own credentials, its own env, and its own **named database**. The copies do not share a token. They do not each run a Postgres process.

Heavy clipping stays local. Probe, ffmpeg, auto-editor, the listen clips, the aligner, and the cut run on the machine that has the files and the GPU.

RackNerd is 4 vCPU / 4 GB. Isolation is tenancy, not a second warehouse.

**Shared data plane (host systemd, not Compose).** One Postgres. One Redis. They start with the machine. Gaming uses database `clipfarm_gaming` and Redis DB 1. Crypto uses `clipfarm_crypto` and Redis DB 0. Misc uses `clipfarm_misc` and Redis DB 2. A further channel would be another database and another Redis DB index, not another daemon. Roles do not share passwords. `FLUSHALL` without an ACL that confines a channel is a bug in ops, not a reason to run two Redises.

**App plane (Docker).** FastAPI and the **upload** RQ worker are containers, one pair per channel. The upload **crontab** is Stage 6.5 on the host (not a Compose service in Stage 6). Naming the box does not build the door. Postgres and Redis are **not** in those Compose files on RackNerd. Stage 3 Compose on the laptop may still run Postgres and Redis as service containers; that is a local wipe story, not the VPS.

The **cook** RQ worker is not a RackNerd container. The operator's window is also on this machine: pywebview loads the laptop till at `http://127.0.0.1`. That window is specified under **User interface**. It does not run on RackNerd.

```
GPU box (local)                         RackNerd (4 GB)
├── pywebview → http://127.0.0.1        systemd:
│   FastAPI → HTMX → OpenClaw (`resolve_operator_intent`)   Postgres → clipfarm_gaming | clipfarm_crypto | clipfarm_misc
│   QUERY → operator MCP (inspect)                    Redis     → DB 1            | DB 0            | DB 2
├── Cook RQ worker                      Docker (per channel):
│   probe, ffmpeg, aligner,               FastAPI
│   cut, frame, YOLO                      Upload RQ worker
└── today's clips/         --batch-->     Host crontab (Stage 6.5 upload cadence)
                                          Config (env, not git)
```

Playwright is not resident. At most one browser on the box, and only when that channel's fallback is on. Two Chromiums plus two Postgresses is how this machine dies.

### Transport / Sync

Two machines, one artefact. The cook writes `render_{stream}_{jobId}/clips/` on the GPU box when the stream name is known. The upload worker reads files only from a known tree on RackNerd. A ticket cannot post a file it cannot open.

**Control plane.** The GPU box reaches the **host** Redis and Postgres over **Tailscale**. Those daemons bind to that overlay, not to a public `0.0.0.0`. An SSH tunnel is the fallback when Tailscale is down, not a second design. The cook worker is an RQ worker on the GPU box, subscribed to that channel's Redis DB. It is not a container on RackNerd.

**Data plane.** Discovery finds three live candidates and three VODs. The cook makes the clips and stores them on the laptop. Shelf ranking keeps **one clip per stream** (highest score). The **listing door** writes `listing.json` (title, description, hashtags) for each of the day's five before they leave. The **sync door** sends those five mp4s and their listings to RackNerd (`rsync` over SSH, argument list, `env=safe_subprocess_env()`). The composition root is `python -m sync --remote <rsync-dest> <mp4> [<mp4> ...]` (loads env, plans the batch, runs rsync). It does not score the shelf, does not write listings, and does not upload; the operator (or a later scheduler) supplies the publish-five paths and remote. For now each channel publishes five clips in a day, fifteen files across gaming, crypto, and misc, and a later count replaces that size. Five more scored stream-winners stay for the next day. Once a published clip has landed, that clip file and its listing are deleted from the laptop. A file that did not arrive stays. Upload is refused while a clip's copy or listing is missing. The till still does not call Graph. Sync does not recut and does not rewrite listing copy. Sync is not S3, R2, or NFS. RackNerd deletes that clip (and its listing) from its tree only after the YouTube, Instagram, and TikTok records for it are all `uploaded`. The five that are waiting are not that batch: they stay and join the next pool. A clip that already waited, and is not one of the next day's five, is removed. A second clip from the same stream is not uploaded. Discovery is not on a clock. The source recording, the wav, and the listen tiles stay on the laptop. They are not the clip.

**Stage 3** posts from the cook disk on one machine. **Stage 4.5** is the vision Qwen gate and `aigateway`. **Stage 6** is listing (description + hashtags), this handoff, and the RackNerd layout (host Postgres/Redis, Docker till and upload only), then the desktop UI: pywebview at `http://127.0.0.1`, one HTMX search bar posted to OpenClaw, typed requests classified by `resolve_operator_intent` into LINK, FILE, WATCH, or QUERY, and operator MCP inspect tools for QUERY only. **Stage 6.5** is the RackNerd host upload crontab (cadence). An upload worker on RackNerd stays illegal until the copy and listing exist. Do not steal Tailscale, rsync, listing, or a second Postgres container into Stage 1 or Stage 4.5. Do not steal the host upload cron into Stage 6 day one. Do not steal MCP writes into any stage.

---

## Upload

Upload is an output adapter. It runs only against a clip whose file is already on the disk **the upload worker may read**, with that clip's `listing.json` beside it after Stage 6. After Stage 6 that disk is the synced tree on RackNerd, not the GPU box's cook tray unless they are the same machine. The till accepts the request and enqueues it. The worker selects only that platform's scoped credential (`YouTubeCredentials`, `InstagramCredentials`, or `TikTokCredentials`), calls `publisher_for(platform, creds)`, and that function posts using the listing's title, description, and hashtags (packed to that platform's limits). A missing listing fails that upload naming the clip. The till does not call Graph, the YouTube Data API, TikTok, or Playwright.

The approved API is the publisher. The browser is the fallback, and a normal upload does not open it. A missing token, a missing user id, or a file the API will not take fails that upload. The failure names the platform. It does not open Chrome. The operator turns the browser on for one platform only by an explicit choice. The avenue, including quotas and file rules, is `compliance/README.md`.

**Cadence (Stage 6.5).** For now each channel publishes five videos in a 24-hour period. The channels are gaming, crypto, and misc, so a day is fifteen clip files while that count holds. The count can change. It lives in the crontab, not in a Python constant, and the day's batch is that count per channel. The platform quotas are higher. This cap is the studio's, counted per channel. A finished cook does not post. The clock is cron on the RackNerd host, not a loop in the worker. Each run calls the same upload door for one clip that is already on the disk the upload worker may read. A post past that day's count for that channel is not requested. The zone is the host's civil time, set in the cron environment. Stage 6 ships the door and the layout; Stage 6.5 ships the clocks.

YouTube and Instagram take the current five posts spread evenly across the 24 hours, 4 hours 48 minutes apart. A different count splits the same day by the new count. The first of those clocks is chosen in the crontab.

TikTok Studio posts are named at 09:30, 12:00, 15:30, 18:00, 20:00, and 23:00. That list is six clocks and the current count is five, so the crontab posts five of them. Which named clock waits is an operator choice, made in the crontab, not in the publisher. A later count uses as many of those clocks as that count allows.

**Retention.** After the six cooks are scored, **at most one clip per stream** may enter the shelf (that stream's highest score). Lower-scoring clips from the same stream are **unsuccessful**: copied into `clip farm videos/clips/unsuccessful/` on the laptop only, kept for **three days** for operator quality review, then deleted from disk. They are not uploaded and they are not synced to RackNerd. The pool is those stream winners plus the five that waited from the day before (also one per stream). The ten highest scores stay. The first five go up that day into `clip farm videos/clips/successful/` with a Stage 6 `listing.json` (title, description, hashtags) and are sent to RackNerd when Stage 6 sync exists. The other five of those ten stay for the next day only when they were cooked today. A clip that already waited, and is not one of the five that go up, is unsuccessful (same three-day laptop review). It does not wait a second day on the shelf. Anything outside the ten is unsuccessful. That shelf wait is its own 48-hour clock. The unsuccessful review hold is a separate three-day clock. The VOD search horizon is a separate 48-hour clock. Successful clips remain in the successful folder until a message records that YouTube, Instagram, and TikTok are all `uploaded`; then the successful laptop copy and its listing may be removed. RackNerd holds the synced copy and listing until those three records are `uploaded`, then deletes them there. One `uploaded` record leaves the RackNerd file for the platforms still waiting. Source media used for review may live under `clip farm videos/source videos/`. A manual job is the next cook. A job already `PROCESSING` finishes. Jobs already `PENDING` stay `PENDING` and cook after it. When the manual clips exist, they take the front of the post queue, still subject to one clip per stream. The day's count still caps how many posts that channel makes in a day. The record is the notification. TikTok reaches `uploaded` when the Studio Playwright post completes (Post → Post now when needed). Discovery is not scheduled. The ranking is `arrange_shelf`. It does not upload and it does not delete a file; the library, listing, and sync doors do that when they exist. A failed upload leaves the RackNerd file and the successful laptop copy, so the same door can be asked again. A later platform still finds the file. The successful file is removed only after the third of those records is `uploaded`.

**Publishers.** `youtube`, `instagram`, and `tiktok` are three functions behind the same door and the same upload record. Each takes a clip and its own narrow credential dataclass (`YouTubeCredentials`, `InstagramCredentials`, or `TikTokCredentials`), and returns a public URL when the platform provides one, or raises. Adding a platform is a new function on that map, not a new job type. The rail stores the URL or the error. It does not learn the host.

**Instagram** calls the Content Publishing API. `InstagramCredentials` carries `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID`, popped at worker startup from that instance's config. The publisher offers the one mp4 at a `video_url` Meta can fetch (running `cloudflared` with a scrubbed subprocess environment), polls until the container is `FINISHED`, calls `media_publish`, and returns the permalink. Caption is the listing description plus formatted hashtags, cut to Instagram's limit. The address closes when the call ends. This door publishes the Reel. It does not read `instagram.json`.

**YouTube** calls `videos.insert` using `YouTubeCredentials` (`YOUTUBE_REFRESH_TOKEN`, `YOUTUBE_CLIENT_FILE`). The publisher sets `privacyStatus` to `public`. Snippet title and description come from the listing (hashtags appended to the description). The video is visible when the insert finishes. The scope is `youtube.upload`.

**TikTok** posts through Playwright on TikTok Studio (`tiktok.com/tiktokstudio/upload`). `TikTokCredentials` is the `UPLOAD_SESSION_DIR` folder holding `tiktok.json` (`storage_state`). The publisher attaches the clip, fills the caption from the listing (description + hashtags, cut to Studio's limit), clicks **Post**, and confirms **Post now** when the content-check modal appears. Success is the Studio content page (or equivalent posted signal). Web Studio does not offer a reliable Save draft control on this account; phone Drafts are a different pool. This instance does not call the Content Posting inbox API for day-to-day posts.

**Session.** TikTok (and any other browser publisher) reads a `storage_state` file. One file per platform, outside the repo, created by the operator from a logged-in browser (cookie export into `tiktok.json` is fine). The studio does not ask for a password and does not type credentials. `UPLOAD_SESSION_DIR` names the folder. An empty variable fails that upload with `UPLOAD_SESSION_DIR is not set`. A missing file fails that upload naming the platform. The cookie file is not an API token.

**One browser.** Playwright, Python, job-scoped. The upload runs inside `async with async_playwright() as p:`. The worker loads that platform's `storage_state`, opens that platform's upload page, attaches the clip file, sets the caption, and submits. Leaving the block, including by an exception, closes the browser. The worker also handles `SIGINT` and `SIGTERM` by closing that browser before the process exits. A hard kill does not run those handlers. The browser is started in an OS job bound to the worker, so the kernel reaps it when the worker dies, including on that kill. One upload at a time. An always-on browser is not part of the studio. On Windows the laptop desktop is used; on Linux the cook image may start Xvfb.

**Result.** `uploaded` stores the public URL when the platform returns one. A YouTube insert set to `public` returns a watch URL. A TikTok Studio post may leave the Studio content URL when no public watch link is shown yet. `failed` stores the error and leaves the mp4 where it was. One platform's `uploaded` also leaves the mp4. The file is removed only after YouTube, Instagram, and TikTok are all `uploaded`, as in **Retention**. A failed upload can be requested again. A second request while that platform is uploading is rejected.

**Not this adapter.** Multi-account rotation, fingerprint evasion as a posting product, posting on behalf of anyone but the operator of that instance, a silent fallback from a missing token to the browser, and treating a platform's upload page as the proof that the clip exists. The hook banner on the clip file is paint in the workshop. It is not an upload trick and it does not rotate accounts.

---

## Failure

| Situation                                          | Record                                                                                 |
| -------------------------------------------------- | -------------------------------------------------------------------------------------- |
| Bad source at the door                             | No job row.                                                                            |
| Acquisition, probe, Gemini, align, or ffmpeg fails | `FAILED` with a non-empty error. No clip is `COMPLETED`.                               |
| Transcript exists and zero clips are legal         | `FAILED`. The error names that no clip survived the cut rules.                         |
| Vision log missing                                 | That signal is absent. The job continues on the spines that exist.                     |
| Vision log unreadable                              | That signal fails only. The job continues.                                             |
| Framing nudge is illegal                           | The clip keeps the span and file from the cut.                                         |
| the hook banner fails | The clip file from the cut is kept. The job does not fail for polish.      |
| At least one clip file written                     | `COMPLETED`. Dropped passages are not rows.                                            |
| Upload credential missing, the API refuses, or the fallback page fails | That upload is `failed`. The job stays `COMPLETED`.                        |
| Worker crashes while `PROCESSING`                  | A background sweep in the till (every 60 s) finds `PROCESSING` jobs whose `updated_at` is older than the RQ fuse plus ten minutes, marks them `FAILED` with "worker stopped before the job finished", and shouts the row. A job the worker finishes first keeps the worker's answer. |

Disk cleanup of the cook tray is best-effort. It is not a database transaction.

---

## User interface

The studio UI is a native desktop window. pywebview opens one window onto the laptop till at `http://127.0.0.1`. The window is a frame only. It loads that URL and nothing else. It does not cook, does not write the ledger, does not perform discovery, and does not run on RackNerd. Closing the window closes the frame. The API, the worker, and any running job continue.

```
Desktop App
┌─────────────────────┐
│ pywebview window    │
│ http://127.0.0.1    │
└──────────┬──────────┘
           ↓
      FastAPI
           ↓
      HTMX (one search bar)
           ↓
       OpenClaw (`resolve_operator_intent`)
           ↓
   LINK → pending admission → confirm
   FILE → capability grant → confirm → sync
   WATCH → SSE (read-only)
   QUERY → operator MCP (inspect only)
```

The page inside that window is FastAPI Jinja2 templates and HTMX. There is no React, Electron, Webpack, Node.js build, or client-side state machine.

The interface is one search bar and one result surface. Typed requests go through that bar only.

The search bar is wired to OpenClaw through HTMX. The only door is **`resolve_operator_intent`**: an http(s) URL is LINK, a path or `file://` is FILE, `watch` / `follow` / `job <id>` is WATCH, everything else is QUERY. Exactly one of those four. No model invents a fifth door or rewrites LINK/FILE/WATCH. Intent classification stays keyword/regex; Qwen is not the intent classifier.

A spinner sits inside the search bar. The form uses `hx-indicator` to point at that spinner. The spinner is visible while the request is active and hidden when the returned fragment arrives. The spinner is HTML and CSS only. It is not a second progress model.

The search bar accepts four things. This window belongs to one deployment, and that deployment is one channel. Gaming, crypto, and misc are three apps, each with its own window. This window does not ask which channel.

**Link.** An http or https URL is treated as a manual source. OpenClaw shows the admission flow:

1. The source is displayed.
2. OpenClaw displays a confirmation.
3. The operator confirms.
4. Admission creates the job.

Words do not bypass the confirmation step. A manually admitted source is placed at the front of the waiting queue, and the waiting-job limit does not refuse it. That limit bounds discovery and `POST /jobs`, not a link the operator pasted and confirmed. Existing clips already on disk are unchanged. Retention rules still apply.

**File.** A path, Windows path, or `file://` URL in the bar is FILE. The file grant is explicit. OpenClaw does not infer it from a model. That grant is the one in **Provider identity and capabilities**. After FILE resolves:

1. `grant_file_sync` validates the file and mints the grant.
2. OpenClaw displays a confirmation.
3. The operator confirms.
4. The sync door receives the file.

The search bar must not execute sync. The file action is sync only. It does not create a path job, discover a source, cook media, or publish to a platform.

**Query.** Everything that is not a link, file, or watch request is QUERY. QUERY is read-only. The till routes QUERY through `door/search_policy.py` in two local steps: **(1) route** — an injected **local** Qwen Instruct client (`local_qwen`, laptop localhost — not OpenRouter, not `aigateway`; `enable_thinking=False`, max_tokens ≤ 256, timeout ≤ 12s) proposes one inspect tool and arguments; the proposal is allowlist-validated, then operator MCP runs that read; **(2) narrate** — a second local Qwen call (`enable_thinking=False`, max_tokens ≤ 120, timeout ≤ 12s) turns the question plus MCP records into 1–3 plain sentences. Primary UI is that grounded prose (HTML-escaped), not inspect JSON. Empty MCP results short-circuit to deterministic `"No matching records found."` with **no** narrate call. On route timeout, connection error, empty/unusable reply, malformed output, or a forbidden/unknown tool, the bar falls back to local keyword `route_question` and logs `fallback_used: true`. On narrate timeout, empty reply, or tool-shaped JSON instead of sentences — after MCP already returned records — the bar falls back to inspect HTML (`format_inspect_html`), logs `prose_fallback: true`, and does **not** refuse. One-sentence refusal (`UNANSWERABLE_QUERY`) is only when **no** inspect tool ran (route miss + keyword miss). It must not hang or crash. No `OPENROUTER` key is required for QUERY. UI never holds keys and never calls Qwen or `aigateway` directly. Answers stay ledger/MCP facts. QUERY changes no row, creates no job, requests no upload, and grants no capability. OpenClaw must not use MCP for publish, upload, delete, sync, approve, confirm, admit, or execute. Those stay behind domain functions and confirmation gates. Job lists (`job.search`, `ledger.search` kind jobs) are a SELECT of job rows plus an optional seated creator as `stream`. They do not hydrate clips. A single job id is `job.status`; OpenClaw then attaches that job's decisions (reason), cost-ledger rows (model and spend), and stored harness reports. Cost questions use `cost.search` and `cost.summarize` on `cost_ledger`. Eval harness questions use `harness.report` on stored fixture reports (MCP does not run the harness). A line neither Qwen (allowlisted) nor the keyword clerk can map is refused in one sentence.

**Watch command.** A request to watch a job returns that job component with its SSE stream attached. The returned component uses `hx-ext="sse"` and subscribes to that job's event stream (`GET /jobs/{id}/events`). The streamed component and the page component are the same markup. The stream does not maintain a second copy of the UI. When active, the SSE view fills the result surface beneath the search bar.

A bare `watch` / `follow` paints every `PENDING` and `PROCESSING` job, then attaches **one** board stream (`GET /watch/events?ids=…` in paint order). Cards do not open their own `/jobs/{id}/events` connections. Each board `message` is the same tagged card markup as first paint; the page replaces only that card. Membership is frozen at connect. A finished card stays on the board. The board stream ends when every listed job is terminal.

```
┌────────────────────────────────────┐
│ Search                             │
│ [ watch job 123               ] ⟳  │
└────────────────────────────────────┘

┌────────────────────────────────────┐
│ Job 123                            │
│ PROCESSING                         │
│ current_step = align               │
│                                    │
│ live SSE updates appear here       │
└────────────────────────────────────┘
```

**Everything else** is QUERY or refused. OpenClaw is not a general agent. `resolve_operator_intent` may not invent a fifth door. Words do not create capabilities. A link or file still waits for confirmation. QUERY still changes no row. A watch command still only attaches that job's SSE view.

The frontend uses plain HTML, HTMX, Jinja2 templates, and a classless CSS framework. React, Webpack, Node.js, Electron, client-side routing, and heavy client-side state management are out of scope.

---

## Operator MCP (read-only)

An inspect surface for the operator, not a second business-logic layer. The model may retrieve information. It must not decide, mutate, or orchestrate.

```
Model → MCP tool → information
```

Illegal:

```
Model → MCP tool → business decision
Model → MCP tool → production mutation
```

**Mental model.** A reading lamp on the ledger. **Analogy.** A night-watch log you can query, not a second captain. **Pattern:** CQRS-lite / read model. **When good:** questions about jobs, candidates, shelf buckets, uploads, decision reasons, and cost-ledger spend or ear failures. **When bad:** MCP admits a source, ranks the shelf as policy, posts a clip, runs the eval harness, or becomes the replay corpus. **Tradeoff:** the operator can ask “why was this clip kept?” or “which model failed the most” without teaching the assistant to publish. You lose “just tell MCP to sync.”

**Packages.** `ledger/inspect.py` is SELECT-only. `query/` maps those rows into structured records and does not import ledger writers. `operator_mcp` exposes tools over stdio JSON-RPC (`python -m operator_mcp`). The process entry reads `DATABASE_URL` once and passes it into `serve`; `server.py` does not read the environment. Discovery, eval, the till, cadence, listing, sync, workshop, and publishers do not import `operator_mcp`. The Docker till image does not need this package.

**Tools (closed set).** Each tool is read-only, deterministic, and side-effect free.

| Tool | Returns |
| --- | --- |
| `ledger.search` | Jobs, decisions, uploads, or clip history matching a needle (optional job `status`). Job rows include `stream` (admitted creator, else URL/path label). No clip hydrate |
| `job.status` | Ledger snapshot: status, `current_step`, clips, error. Not Redis SSE |
| `job.search` | Job listings by needle and optional status. Same listing shape as `ledger.search` kind jobs |
| `candidate.search` | Candidate metadata and state by creator, id, or state |
| `decision.search` | Decision passage and reason |
| `shelf.list` | Current publish / carry / remove by **observing** `arrange_shelf` on completed-job facts. Optional `carry_older_than_hours` uses `jobs.updated_at`. Does not publish |
| `upload.history` | Upload rows; optional status and hours. Hours filter `jobs.updated_at` because uploads have no own clock |
| `upload.search` | Upload errors and public URLs by needle |
| `cost.search` | Billed-call rows from `cost_ledger` (model, provider, fixture/job, units, estimated USD, HTTP status, succeeded). Unknown units stay unknown. Optional needle, `job_id`, `fixture_id`, `succeeded` |
| `cost.summarize` | Calls, successes, failures, estimated USD, wall time grouped by `model` or `provider`. Does not rank selector policy. Does not run the harness |
| `harness.report` | Stored eval harness JSON per fixture (`clip_count`, decisions, seam, script steps). Does not cook. Does not run the harness |

Forbidden tool names: `publish`, `upload`, `delete`, `sync`, `approve`, `confirm`, `admit`, `execute`. `upload.history` is inspect; `upload` is not.

**Not in MCP.** Discovery rules, candidate admission, selector weights, shelf policy (beyond listing the current ranking), ledger writes, publishing, upload execution, file sync, capability grants, confirmation gates, the replay corpus, and tests as the source of truth.

**What it is not.** An agentic Clip Farm. A second till. A substitute for `GET /jobs/{id}` SSE. The Stage 7 eval **runner**. MCP may **read** `cost_ledger` and `eval_reports`; it must not cook a fixture or write those tables.

---

## Security

Paths stay under the media root. A client-supplied path outside it never reaches ffmpeg.

ffmpeg, ffprobe, auto-editor, yt-dlp, Streamlink, cloudflared, and Xvfb are invoked as argument lists with `env=safe_subprocess_env()` (`config/loader.py`), a minimal allowlist (`PATH`, `HOME`, `TMPDIR`, `USERPROFILE`, `SYSTEMROOT`), so child processes never inherit studio secrets.

Script text is untrusted. A semantic provider's passages and reasons are untrusted, whichever technique produced them. A chat export is untrusted. A vision detection is untrusted. Aligner times are untrusted until `transcript_from_words`. Cut times come from the transcript after that check. A signal never supplies them. A framing nudge that leaves the word boundaries is discarded.

Provider secrets (`WHISPER_LARGE_V3_TURBO`, `CLOUDFLARE_ACCOUNT_ID`, `UNIVERSAL_2`, `GEMINI_API_KEY`, `DEEPSEEK` / `DEEPSEEK_API_KEY`, `OPENROUTER`, upload tokens, client secrets, the YouTube Netscape cookie jar (`youtube-cookies.txt` / `YOUTUBE_COOKIES_FILE`), and the browser fallback's `storage_state` files) live in that instance's config and are not in git. They are loaded once at the composition root via `config.env.load_env()`, popped out of `os.environ` by `config/loader.py` into narrow frozen dataclasses (`config/credentials.py`) whose secret fields set `field(repr=False)`, and passed to the exact provider that needs them. That provider calls `aigateway` for billed vendor HTTP. Provider modules in `workshop/` do not import `config.env`, do not read secrets from `os.environ`, and do not instantiate vendor SDKs. `aigateway` is the only importer of those SDKs.

SQL values are bound parameters. The statement text is not built by joining a path or an id into the string.

---

## Behavioural governance

Test-side map of what the studio already promised. It does not cut, admit, sync, or upload. It does not change production behaviour.

**Traceability.** `tests/traceability.yml` lists functional requirements (externally observable behaviours), invariants (rules that must always hold), and impossible states (configurations the domain must forbid). Each FR and INV names `checked_by` pytest ids. Each IMP names `forbidden_by` pytest ids, type constraints, or validation. Internal implementation details are not FRs.

**Replay corpus.** `tests/corpus/` holds structured JSON fixtures only: `inputs/`, `expected/`, and `replay_runner.py`. No binary assets. Expected outcomes are hand-authored and never auto-updated. Only explicitly approved volatile fields may be normalized before compare; any other diff fails. The initial Clip Farm fixtures cover discovery seat allocation, the candidate admission gate, failed-stream spare selection, shelf ranking, and one-clip-per-stream retention.

**What it is not.** The Stage 7 eval harness. A second production path. Permission to skip unit tests that already prove a door.

---

## Eval harness

The last door. It does not cut, select, or upload. It runs the workshop against a fixed set of real streams and writes structured telemetry and cost so a change in ears, models, or selector weights is measurable.

**Fixture set.** Five to ten real stream clips the operator already has the right to use. Each fixture is a local media file plus optional chat sidecar, under a path outside git. Duration stays inside the four-hour probe cap. The set is small on purpose: enough to see a regression, not a second studio. GitHub Actions does not hold these files or the provider keys. The harness runs on the machine that already cooks.

**One run.** For each fixture the harness cooks through acquire (or the local path), probe, transcript, signals, select, cut, and frame. It does not call `publisher_for`. A failed cook is a failed fixture with a named error, not a silent skip.

**Telemetry.** One structured record per fixture and per workshop step: wall time, which ear or model answered, whether a fallback ran, clip count, and whether the job completed. The record is JSON the operator can diff. It is not SSE and it is not a substitute for the job ledger. For the script step it must include the cook tray's `script_telemetry.json` fields: per-tile winner and model, every ear attempt's role (success or failure), `api_calls`, `rate_limited_calls` (429s), and estimated cost. Quotas and list rates live in `aigateway/QUOTAS.md`. For align it must include `seam_telemetry.json`: `mismatch_count`, sample grout disagreements, and that mismatches do not fail the job. For select it must include `decisions.json`: each kept window's score, chooser, cells, and the semantic **reason** when the provider gave one.

**Cost ledger.** One row per provider call (or per ear) for that run: provider identity, model, input and output units the vendor bills (tokens, seconds of audio, or requests), estimated cost in that instance's currency, HTTP status when known, whether that ear was responsible for success or failure on its tile, and the fixture id. Postgres holds these rows. Redis does not. A missing vendor usage field is stored as unknown units, not as zero cost. The cost ledger does not change a job's status, a selector score, or a clip file. Stage 7 ingests `script_telemetry.json`, `seam_telemetry.json`, `decisions.json` (and later sibling step files) into these rows; it does not invent a second pricing card outside `aigateway/QUOTAS.md`.

**What it is not.** A unit test that stubs HTTP. A live upload. A benchmark that retunes weights inside the same run. Prompt-ops as a product. Operator MCP: the harness writes telemetry, cost rows, and `eval_reports`; `cost.search` / `cost.summarize` / `harness.report` **read** them and must not run the harness.

---

## Out of scope

Node, a users table, more than one channel inside one instance, account rotation, a Redis cluster, two Postgres processes or two Redis processes on RackNerd, Postgres or Redis in RackNerd Compose, WebSocket, five services for one GPU, ranked and overlapping clips as two rules at once, a stealth uploader, React or heavy frontend frameworks, Electron, client-side routing, a pywebview window pointed at any host other than `127.0.0.1`, and an agentic farm in which MCP (or OpenClaw) admits, cooks, syncs, uploads, or confirms.



