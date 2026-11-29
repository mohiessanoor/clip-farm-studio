# Clip Farm Studio — spec

End state of this folder. The learning journey, including what is deliberately not built yet, lives in `README.md`. When this file and the journey disagree about the finished product, this file wins. When they disagree about what to build this week, the journey wins.

One person. One channel per instance. Python only. Heavy clipping stays on the local machine. Studio Server, on RackNerd, hosts the door, the book, the rail, and the publishers.

---

## What it does

A stream goes in. An operator may submit it, or the studio may discover it. A stream is an http/https URL, or a file under the studio media root. The studio cuts that stream into several clips of about a minute and leaves each clip as a file you can play. Signals suggest which moments are worth cutting. Three spines share the stream's clock: the transcript, chat, and vision. They are written into one annotated script. The selector lays the signals in one matrix, a column per signal kind, and scores each moment with a weighted dot product. It keeps at most five. The transcript turns a chosen moment into an exact word span. ffmpeg cuts on that span. A corner webcam may be stacked over gameplay. Quiet is then stripped on the clip file, a hook banner is burned for the opening seconds, and a small punch-in re-encodes the picture. Gemini then watches each clip and may nudge the ends so the frame does not crop a subject and the clip does not start or end awkwardly. The nudge still lands on a word boundary. Those later paints do not rewrite the word clocks.

A job is finished when those files exist. Posting a clip to YouTube, Instagram, or TikTok is a later step on that file, through that platform's approved API. A missing upload does not erase the clip, and a clip that was never cut cannot be posted. The object is not to beat human clipper. It's to be good enough and utilise ai scale.

---

## Doors

| Door                                    | Request                                                                | Result                                                                                                                               |
| --------------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `GET /health`                           | —                                                                      | The API process is up.                                                                                                               |
| `POST /jobs`                            | `{ "sourceType": "path", "path" }` or `{ "sourceType": "url", "url" }` | `{ "id" }` immediately. The body is rejected before a row exists when the path escapes the media root, or the URL is not http/https. |
| `GET /jobs/{id}`                        | —                                                                      | The same HTML the SSE stream would have swapped in for this row. Unknown id is 404.                                                  |
| `GET /jobs/{id}/events`                 | —                                                                      | SSE. Progress, then a terminal event.                                                                                                |
| `POST /jobs/{id}/clips/{clipId}/upload` | `{ "platform": "youtube" \| "instagram" \| "tiktok" }`                 | Starts an upload of that one file. Returns the clip's upload record. Does not cut anything.                                          |

Extra fields on a body are rejected. The API process never calls ffmpeg, ffprobe, auto-editor, Gemini, Qwen, YOLO, the aligner, Playwright, or a platform upload API.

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

Seam duplicates are removed by absolute time, not by matching text. A slice's start on the full wav is `index * (slice length − overlap)`, taken from the slice index. A word's absolute start is that slice start plus its offset inside the slice. A word whose absolute span already lies inside the previous slice is the duplicate and is dropped. The text is only a checksum that the dropped word is the same word. A checksum mismatch does not move the boundary and does not merge by spelling. It fails the align.

### Signal

Evidence that a moment may be worth clipping. A signal is not a clip, and it is not a cut time. Signals suggest moments. Three kinds exist. The semantic signal is required. Chat and vision may be absent. The selector reads every signal available for a job.

**Chat heatmap.** Derived from replay chat. Sources are a YouTube chat replay, a TwitchDownloader export, or a Kick chat replay. The record is activity peaks and candidate moments. A peak names a time of heavy chat and a strength. It does not name a word, a start, or an end. That strength is the chat cell in the selector's matrix. It is not the selector's policy weight. When no chat source exists, this signal is absent. A missing heatmap does not fail the job. A chat export that cannot be read fails that signal only.

**Semantic provider.** A provider that derives meaning-based signals from a transcript. The implementation may use an LLM, a local model, embeddings, rules, a classifier, or another technique. The studio depends on the signal, not on the implementation. A signal may name a passage, a story, a reaction, a claim, a joke, or another moment likely to work as a clip. Each suggestion is text. The provider does not produce cut times. A time in that reply is discarded.

**Vision detections.** YOLO and Qwen3-VL share this signal the way the aligner and Gemini share the transcript. YOLO, through the `ultralytics` library, samples the acquired file at 2 frames per second and owns the timestamp. Each sample is one ffmpeg seek. There is no frame cap: a long file yields a long scan and one OpenRouter POST per hit. The PyPI project named `yolo` is an unrelated AWS tool and is not this detector. Sampling does not overlap a cook. Every detection is one event: that timestamp and what the detector saw. Qwen3-VL (`qwen/qwen3-vl-8b-instruct`), through OpenRouter chat completions, reads those frames and names what the moment means. A time in the Qwen reply is discarded. The event keeps the YOLO timestamp. The event does not name a word, a start, or an end. When no detections were produced, this signal is absent and the job continues. When Qwen cannot name a frame (busy, bad JSON, or a missing `OPENROUTER` key), that hit still keeps the YOLO clock and an empty label. One failed OpenRouter POST does not blank the other frames. A detection log that cannot be read fails that signal only.

**Annotated script.** The master timeline. It lays the transcript, the chat peaks that exist, and the vision events that exist on one clock. It is the selector's input. It is not a clip and not a cut list.

**Preferred models.** These are the models the studio reaches for. Another model may emit the same signal. The signal shape does not change.

| Signal | Preferred model | Call |
| --- | --- | --- |
| Semantic | `gemini-3.1-flash-lite` | Gemini Batch API |
| Chat logs | `deepseek-flash` | DeepSeek batch. Fallback `gemini-2.5-flash-lite` on the Gemini Batch API |
| Vision | YOLO for the timestamp, Qwen3-VL (`qwen/qwen3-vl-8b-instruct`) for the reading | OpenRouter chat completions, one POST per frame. YOLO runs locally |

Semantic and chat use a batch. Vision names each YOLO frame through OpenRouter, one chat completion at a time, then stitches the replies into the same JSONL shape the event parser already reads. A failed line is an empty name, not a failed job. Those calls do not cut, do not set a weight, and do not run in their own process. `OPENROUTER` stays in the environment, not in git. A clock in a semantic reply is still discarded. A chat peak is still a time and a strength. A vision event still keeps the YOLO timestamp, and a time in the Qwen reply is discarded. Keys for these calls stay in the environment, not in git. The word script and the framing nudge are not these three calls.

Gemini is the preferred caller for the word script and the semantic signals. When Gemini answers that it is busy, that same job goes to DeepSeek. The word script uses DeepSeek speech-to-text, because the input is audio. Semantic passages use `deepseek-flash`, because the input is text. Chat logs prefer `deepseek-flash` first. When DeepSeek answers that it is busy, chat logs go to `gemini-2.5-flash-lite`. A clock in a DeepSeek reply is discarded the same way. Vision stays YOLO and Qwen3-VL. `DEEPSEEK` stays in the environment, not in git.

**Prompt cache.** Every LLM call puts the shared instruction first and the changing material after it: one listen clip, one chat log, one transcript, or the frames for one moment. That prefix is what the provider can cache. Gemini 2.5 can take an explicit cache once the shared prefix reaches 2,048 tokens. Below that, the same order is what implicit caching uses. A shared prefix at or above the model's minimum is created once for the job and referenced by the later calls. DeepSeek text calls and Qwen3-VL use that same prefix order. DeepSeek speech-to-text has no instruction to cache. A cache expires. A miss still runs the request. The cache is not the ledger.

### Selection

The selector scores legal windows. It does not special-case chat, semantic, or vision. It does not pack those windows. Packing is already done from the transcript (`legal_spans`): 25 to 75 seconds, word boundaries, inside the probe duration.

Each packed span is a row of one matrix. Each column is one signal kind, in a fixed order. A cell is the strongest overlapping signal of that kind. A signal that does not overlap the span, or is absent, is 0. A chat peak contributes its strength. A semantic passage or a vision event that overlaps and carries no strength of its own contributes 1.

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

### Clip

One artefact of one job. It stores the inclusive word span, `start_seconds`, `end_seconds`, the passage text, and the path of the mp4. `end_seconds > start_seconds`. Both ends sit on word boundaries from the transcript. Those clocks are source times. After silence is cut from the file, the playable duration may be shorter than `end_seconds - start_seconds`. The file is under `render_{jobId}/clips/`.

### Upload

One attempt to post one clip to one platform. It stores the platform, `not_requested | uploading | uploaded | failed`, an error when failed, and the public URL when the platform shows one. A clip may have one upload record per platform. The job's `COMPLETED` state does not read this record.

### Stores

Postgres is the book: `source_videos`, `discovery_candidates`, `jobs`, `signals`, `decisions`, `generated_clips`, `uploads`. After a cook, the worker writes the signals and the selector decisions for that job. Redis is the rail and the live SSE shouts. Redis is not the list of clips, signals, or decisions. The worker writes the book. The API inserts `PENDING` and never sets `PROCESSING`.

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

Examples: admit candidate, emit signal, create clip decision, upload clip.

A provider is not trusted because it has an identity. A provider is trusted only for the capability granted to it.

The studio runtime grants capabilities. Providers are not self-authorising. A provider receives capabilities from the studio for one operation only.

---

## Selection and cut rules

The selector reads packed legal spans and the signals that exist.

A legal clip is 25 to 75 seconds inclusive, inside the probe duration, and on word boundaries. Those windows are packed from the transcript before the score. The clip start is the first word's start in that window. The clip end is the last word's end. A window that cannot land in that range is never a row.

A signal that overlaps a packed window fills that window's cell for its kind. Semantic mapping has already placed passages on transcript words. Chat peaks and vision events keep the clocks those providers own. The selector does not widen a signal into a new span.

Overlapping legal windows are not both kept. The higher score stays. A tie keeps the earlier start. Rank never keeps two overlapping spans. At most five legal clips are kept, highest score first. Fewer than five is still a completed job when at least one file exists. Zero legal clips is a failed job, not a completed job with nothing in it. When the job has no signals, the same packed windows are taken in even spacing, at most five. When signals exist but none overlap any packed window, every score is 0 and the same even spacing is used.

ffmpeg cuts the source media on those word times. One mp4 per clip. If a small person box sits in a corner (about 2% to 35% of the frame, sampled once near the start), that crop is the webcam and the leftover rectangle is gameplay: webcam on top, gameplay below, 1080 wide. A miss, a full-frame person, or a detector error is a plain cut. That layout sample is not a vision signal.

On the clip file, not the source, three polish passes run in order. auto-editor cuts pauses, breaths, and silent gaps. ffmpeg `drawtext` burns a bold hook: the first sentence of the highlight script, for the first three seconds of playback. ffmpeg `zoompan` punches in to 1.05 for a short beat every four seconds and re-encodes the picture. Source word clocks are not rewritten. A failed polish pass leaves the file from the previous pass. The full-length burned-in caption file is not a clip and is not required for `COMPLETED`. The hook banner is not kinetic captions.

Gemini then watches each clip. It may move the start or the end so the frame does not crop a subject and the clip does not begin or end awkwardly. The moved span must stay on word boundaries, inside 25 to 75 seconds, inside the probe duration, and clear of the other clips. ffmpeg recuts that one file with the same layout when one exists, then the same three polish passes. A nudge that fails those rules leaves the original span and the original file.

---

## Source acquisition

Source acquisition occurs before probe.

The purpose of acquisition is to produce a local media file suitable for the workshop.

Acquisition is separate from discovery. Discovery finds a source. Acquisition obtains the media.

The studio prefers legal, openly available acquisition mechanisms appropriate to the source type. Examples:

- Streamlink for live streams.
- yt-dlp for supported video-on-demand sources.
- A file already present under the media root.

The workshop depends on a local media file. It does not depend on a particular acquisition tool.

Acquisition tasks operate on a human-like request cadence to prevent IP bans, shadowbans, or rate limits from external platforms.

Replacing one acquisition implementation with another does not change the source model, probe model, transcript model, signal model, selection rules, clip model, or upload model.

---

## Workshop order

One worker process, in this order, for one job:

1. **Acquire** the source into the job tray.
    - A local path is used directly.
    - A supported VOD may be acquired through yt-dlp.
    - A supported live stream may be acquired through Streamlink.
    - Acquisition uses argument lists, not shell strings.
    - Fail the job when the source cannot be acquired.
2. **Probe.** Fail the job when a required fact is missing or the duration exceeds 4 hours.
3. **Extract** 16 kHz mono PCM wav. Fail when the probe has no audio.
4. **Slice** that wav into 10-minute FLAC listen clips. A 5-to-10-second overlap is applied between slices to prevent cutting spoken words in half.
5. **Script.** Gemini reads each listen clip through the Files API and returns the script, words only. The instruction is the stable prefix and the clip is the part that changes, so Gemini can cache the instruction. The remote file is deleted after each clip. `GEMINI_API_KEY` comes from the environment. When Gemini answers that it is busy, DeepSeek speech-to-text reads the same clip. `DEEPSEEK` comes from the environment. Clocks in either reply are discarded.
6. **Align.** The aligner stamps clocks on those words against the wav, English only (`distil-large-v3`, `language="en"`). It fails when the first 30 seconds are not detected as `en`. It drops seam duplicates by the absolute offset rule in the transcript record. The text is the checksum, not the key.
7. **Signals.** The semantic provider reads the transcript through the Gemini Batch API, preferred model `gemini-3.1-flash-lite`, and emits meaning-based signals, with any clocks discarded. The chat provider reads a YouTube chat replay, a TwitchDownloader export, or a Kick chat replay through DeepSeek, preferred model `deepseek-flash`, and builds a heatmap when one of those logs exists. When DeepSeek is busy, that chat read goes to `gemini-2.5-flash-lite` on the Gemini Batch API. The vision provider samples the acquired file at 2 frames per second with YOLO, which owns each detection timestamp. Qwen3-VL (`qwen/qwen3-vl-8b-instruct`), through OpenRouter, reads those frames and names the moment. A time in that reply is discarded. A failed name keeps the YOLO clock. That sampling does not overlap Whisper or ffmpeg.
8. **Select** at most five legal clips. Score the matrix with the weight vector, then apply the selection and cut rules above. The transcript, not the signal, fixes each word span.
9. **Cut** one mp4 per legal clip into `render_{jobId}/clips/`. ffmpeg seeks the source on word times and applies the PiP stack when a corner webcam exists. Then auto-editor, the hook banner, and the punch-in run on that file, in that order.
10. **Frame.** Gemini reviews each clip and may nudge its ends. A legal nudge is recut with the same layout and the same polish order. An illegal nudge leaves the file from step 9.

`workshop/transcribe.py` is not on this path. Landmarks and kinetic captions are not on this path. The opening hook banner is a timed `drawtext` stamp, not a kinetic caption track.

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
- optional metadata from that platform

A candidate is not a job, not a clip, and not an upload. Discovery workflow state is separate from job state. A candidate is never `PENDING`, `PROCESSING`, `COMPLETED`, or `FAILED`. Those four words belong only to a job. Finding one does not enqueue work and does not call ffmpeg. Discovery metadata is untrusted. Platform titles, creators, categories, tags, views, and other scraped fields are suggestions until admitted and must not create jobs by themselves.

### Evaluation

A candidate becomes a job only after evaluation. That evaluation is evidence about the whole stream: whether it is worth admitting. It may use the candidate's own fields and any source-level evidence the provider collected. It does not choose clip spans, and it does not write a cut time. Moment signals, the chat heatmap, the semantic passages, and the vision detections, still run only inside a job. Vision sampling waits until the file has been acquired, and it does not overlap Whisper or ffmpeg.

### Admission

The studio promotes a selected candidate by inserting a `PENDING` job for that URL. Admission uses the same rules as `POST /jobs`: the URL must be http/https, and a sixth job waiting is not admitted. The candidate row remains a candidate. The new job is the only thing the workshop runs.

### Autonomous operation

The studio may run unattended when autonomous mode is enabled. It is off unless the operator turns it on. While it is on:

- Discovery providers collect candidates, strictly respecting a human-like polling cadence to avoid IP rate limits.
- Source-level evaluation attaches evidence to those candidates. It does not admit them.
- Admission promotes candidates into jobs, within the waiting-job limit. Admission is that decision. A discovery provider is not.
- Each job runs the workshop order above. The clipping path does not change because the source was discovered.
- Legal clips are generated.
- Uploads may be requested automatically only when studio policy says so. The default policy does not upload. An automatic request uses the same upload door and the same publisher for that platform. It still requires the clip file to exist. A missing credential fails that upload. It does not open a browser.

### Providers

A provider is one responsibility, not a separate API process, and not a decision maker. Discovery emits candidates. The chat provider, the semantic provider, and the vision provider emit signals. The upload provider posts a file it was already told to post. None of them chooses a clip. The selector decides clip spans. Admission decides which candidate becomes a job. One media worker still cuts one job at a time. Discovery does not overlap a cut, and it does not use the GPU. Vision sampling does not use the GPU while Whisper or ffmpeg holds it.

---

## Where it runs

Gaming is one instance. Crypto is another. A later channel is another copy of the same program. Each copy has its own credentials, its own env, and its own database. The copies do not share a token.

Heavy clipping stays local. Probe, ffmpeg, auto-editor, the listen clips, the aligner, and the cut run on the machine that has the files and the GPU.

Studio Server is the Docker host on RackNerd. FastAPI, the worker, and config each have their own container:

```
Studio Server
├── FastAPI
├── Redis
├── Postgres
├── RQ Worker
├── Discovery
├── Upload Providers
├── Cron/Scheduler
└── Config
```

Config holds that instance's env and is not in git. Discovery and the scheduler occupy their boxes when those doors exist. Naming the box does not build the door.

---

## Upload

Upload is an output adapter. It runs only against a clip whose file is already on disk. The till accepts the request and enqueues it. The worker calls `publisher_for(platform)` and that function posts. The till does not call Graph, the YouTube Data API, TikTok, or Playwright.

The approved API is the publisher. The browser is the fallback, and a normal upload does not open it. A missing token, a missing user id, or a file the API will not take fails that upload. The failure names the platform. It does not open Chrome. The operator turns the browser on for one platform only by an explicit choice. The avenue, including quotas and file rules, is `compliance/README.md`.

**Publishers.** `youtube`, `instagram`, and `tiktok` are three functions behind the same door and the same upload record. Each takes a clip and returns a public URL when the platform provides one, or raises. Adding a platform is a new function on that map, not a new job type. The rail stores the URL or the error. It does not learn the host.

**Instagram** calls the Content Publishing API. The credential is `INSTAGRAM_ACCESS_TOKEN` and `INSTAGRAM_USER_ID`, from that instance's config. The publisher offers the one mp4 at a `video_url` Meta can fetch, polls until the container is `FINISHED`, calls `media_publish`, and returns the permalink. The address closes when the call ends. This door publishes the Reel. It does not read `instagram.json`.

**YouTube** calls `videos.insert`. The publisher sets `privacyStatus` to `public`. The video is visible when the insert finishes. The scope is `youtube.upload`.

**TikTok** calls the inbox upload, scope `video.upload`, at `POST /v2/post/publish/inbox/video/init/`. The publisher PUTs the file and stops when the status is `SEND_TO_USER_INBOX`. The call does not send a caption or a privacy level. The operator opens the inbox notification, edits, and presses post. The API does not take that step. This instance does not call Direct Post and does not file the audit TikTok writes for a public Direct Post.

**Session.** The browser fallback is the only reader of a `storage_state` file. One file per platform, outside the repo, created by the operator logging in once in a browser the operator is driving. The studio does not ask for a password and does not type credentials. `UPLOAD_SESSION_DIR` names the folder. An empty variable fails that upload with `UPLOAD_SESSION_DIR is not set`. A missing file fails that upload naming the platform. The cookie file is not an API token.

**One browser.** Playwright, Python, job-scoped, and only after the operator has chosen the fallback. The upload runs inside `async with async_playwright() as p:`. The worker loads that platform's `storage_state`, opens that platform's upload page, attaches the clip file, sets the caption to the clip's passage text, and submits. Leaving the block, including by an exception, closes the browser. The worker also handles `SIGINT` and `SIGTERM` by closing that browser before the process exits. A hard kill does not run those handlers. The browser is started in an OS job bound to the worker, so the kernel reaps it when the worker dies, including on that kill. One upload at a time. An always-on browser is not part of the studio.

**Result.** `uploaded` stores the public URL when the platform returns one. A YouTube insert set to `public` returns a watch URL. A TikTok inbox upload does not return a public URL. The draft stays in the inbox until the operator posts it. `failed` stores the error and leaves the mp4 where it was. A failed upload can be requested again. A second request while that platform is uploading is rejected.

**Not this adapter.** Multi-account rotation, fingerprint evasion as a posting product, posting on behalf of anyone but the operator of that instance, a silent fallback from a missing token to the browser, and treating a platform's upload page as the proof that the clip exists. The punch-in on the clip file is paint in the workshop. It is not an upload trick and it does not rotate accounts.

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
| auto-editor, the hook banner, or the punch-in fails | The clip file from the previous pass is kept. The job does not fail for polish.      |
| At least one clip file written                     | `COMPLETED`. Dropped passages are not rows.                                            |
| Upload credential missing, the API refuses, or the fallback page fails | That upload is `failed`. The job stays `COMPLETED`.                        |
| Worker crashes while `PROCESSING`                  | A background sweep periodically finds stale `PROCESSING` jobs and marks them `FAILED`. |

Disk cleanup of `render_{jobId}/` is best-effort. It is not a database transaction.

---

## User interface

The studio UI is built exclusively with FastAPI Jinja2 templates and HTMX.

One component renders a job from its ledger row. `GET /jobs/{id}` returns that HTML, so a page load is already the state the stream would have reached. `GET /jobs/{id}/events` swaps that same component through HTMX (`hx-ext="sse"`) as the row changes. The page and the stream do not keep two copies of the markup. There is no separate JavaScript build.

The frontend uses plain HTML and a classless CSS framework. React, Webpack, Node.js, and heavy client-side state management are out of scope.

---

## Security

Paths stay under the media root. A client-supplied path outside it never reaches ffmpeg.

ffmpeg, ffprobe, auto-editor, yt-dlp, and Streamlink are argument lists.

Script text is untrusted. A semantic provider's passages are untrusted, whichever technique produced them. A chat export is untrusted. A vision detection is untrusted. Aligner times are untrusted until `transcript_from_words`. Cut times come from the transcript after that check. A signal never supplies them. A framing nudge that leaves the word boundaries is discarded.

`GEMINI_API_KEY`, upload tokens, client secrets, and the browser fallback's `storage_state` files live in that instance's config. They are not in git.

SQL values are bound parameters. The statement text is not built by joining a path or an id into the string.

---

## Out of scope

Node, a users table, more than one channel inside one instance, account rotation, a Redis cluster, WebSocket, five services for one GPU, ranked and overlapping clips as two rules at once, a stealth uploader, and React or heavy frontend frameworks.
