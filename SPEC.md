# Clip Farm Studio — spec

End state of this folder. The learning journey, including what is deliberately not built yet, lives in `README.md`. When this file and the journey disagree about the finished product, this file wins. When they disagree about what to build this week, the journey wins.

One person. One machine. One studio. Python only. 

---

## What it does

A stream goes in. An operator may submit it, or the studio may discover it. A stream is an http/https URL, or a file under the studio media root. The studio cuts that stream into several clips of about a minute and leaves each clip as a file you can play. Signals suggest which moments are worth cutting. Three spines share the stream's clock: the transcript, chat, and vision. They are written into one annotated script. The selector reads that script and keeps at most five highlights. The transcript turns a chosen moment into an exact word span. ffmpeg cuts on that span. Gemini then watches each clip and may nudge the ends so the frame does not crop a subject and the clip does not start or end awkwardly. The nudge still lands on a word boundary.

A job is finished when those files exist. Posting a clip to YouTube, Instagram, or TikTok is a later step on that file. A missing upload does not erase the clip, and a clip that was never cut cannot be posted. The object is not to beat human clipper. It's to be good enough and utilise ai scale. 

---

## Doors

| Door | Request | Result |
|---|---|---|
| `GET /health` | — | The API process is up. |
| `POST /jobs` | `{ "sourceType": "path", "path" }` or `{ "sourceType": "url", "url" }` | `{ "id" }` immediately. The body is rejected before a row exists when the path escapes the media root, or the URL is not http/https. |
| `GET /jobs/{id}` | — | The same HTML the SSE stream would have swapped in for this row. Unknown id is 404. |
| `GET /jobs/{id}/events` | — | SSE. Progress, then a terminal event. |
| `POST /jobs/{id}/clips/{clipId}/upload` | `{ "platform": "youtube" \| "instagram" \| "tiktok" }` | Starts an upload of that one file. Returns the clip's upload record. Does not cut anything. |

Extra fields on a body are rejected. The API process never calls ffmpeg, ffprobe, Gemini, the aligner, YOLO, or Playwright.

**Admission.** At most 5 jobs waiting. The media worker runs one job at a time. Whisper and ffmpeg do not overlap. The browser runs one upload at a time, and it does not overlap a cut on the same machine.

---

## Records

### Job

Identity, source, `PENDING | PROCESSING | COMPLETED | FAILED`, and `current_step`.

The step is its own closed set: `probe`, `extract`, `script`, `align`, `signals`, `select`, `cut`, `frame`, and later `upload` only while an upload is the active work. Status and step stay two fields.

| Status | Step | Clips | Error |
|---|---|---|---|
| `PENDING` | none | none | none |
| `PROCESSING` | one step | — | none |
| `COMPLETED` | — | at least one clip on disk | none |
| `FAILED` | — | — | non-empty |

A completed job with an empty clip list cannot be stored.

### Source

`path` or `url`. A path resolves under the media root. A URL is http or https and has a host.

### Probe

A measurement, not a signal. The probe label holds width, height, sample aspect, display aspect, frame rate, time base, duration, and audio or null. A missing required fact is not a probe. Duration and the other facts validate transcripts and clip boundaries. A probe never suggests a moment.

### Script

The words Gemini returned for the whole stream. No clocks. A clock in that reply is discarded.

### Transcript

Those words with a start and an end from the aligner. A word that ends after the probe duration is illegal. The transcript is the only source of legal word boundaries and of cut times.

Seam duplicates are removed by absolute time, not by matching text. A slice's start on the full wav is `index * (slice length − overlap)`, taken from the slice index. A word's absolute start is that slice start plus its offset inside the slice. A word whose absolute span already lies inside the previous slice is the duplicate and is dropped. The text is only a checksum that the dropped word is the same word. A checksum mismatch does not move the boundary and does not merge by spelling. It fails the align.

### Signal

Evidence that a moment may be worth clipping. A signal is not a clip, and it is not a cut time. Signals suggest moments. Three kinds exist. The semantic signal is required. Chat and vision may be absent. The selector reads every signal available for a job.

**Chat heatmap.** Derived from replay chat. Sources are a YouTube chat replay, a TwitchDownloader export, or a Kick chat replay. The record is activity peaks and candidate moments. A peak names a time of heavy chat and a weight. It does not name a word, a start, or an end. When no chat source exists, this signal is absent. A missing heatmap does not fail the job. A chat export that cannot be read fails that signal only.

**Semantic provider.** A provider that derives meaning-based signals from a transcript. The implementation may use an LLM, a local model, embeddings, rules, a classifier, or another technique. The studio depends on the signal, not on the implementation. A signal may name a passage, a story, a reaction, a claim, a joke, or another moment likely to work as a clip. Each suggestion is text. The provider does not produce cut times. A time in that reply is discarded.

**Vision detections.** YOLO, through the `ultralytics` library, samples the acquired file at 2 frames per second. Sampling does not overlap a cook. Every detection is one event: a timestamp and what was seen. The event does not name a word, a start, or an end. When no detections were produced, this signal is absent and the job continues. A detection log that cannot be read fails that signal only.

**Annotated script.** The master timeline. It lays the transcript, the chat peaks that exist, and the vision events that exist on one clock. It is the selector's input. It is not a clip and not a cut list.

### Selection

The selector reads the signals that exist and chooses passages. A moment supported by more than one signal is preferred to a moment supported by one. Signals may disagree. Preference never overrides transcript legality, probe duration, the non-overlap rule, or the clip duration rule.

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

One artefact of one job. It stores the inclusive word span, `start_seconds`, `end_seconds`, the passage text, and the path of the mp4. `end_seconds > start_seconds`. Both ends sit on word boundaries from the transcript. The file is under `render_{jobId}/clips/`.

### Upload

One attempt to post one clip to one platform. It stores the platform, `not_requested | uploading | uploaded | failed`, an error when failed, and the public URL when the platform shows one. A clip may have one upload record per platform. The job's `COMPLETED` state does not read this record.

### Stores

Postgres is the book: `source_videos`, `discovery_candidates`, `jobs`, `signals`, `generated_clips`, `uploads`. Redis is the rail and the live SSE shouts. Redis is not the list of clips or of signals. The worker writes the book. The API inserts `PENDING` and never sets `PROCESSING`.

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

| Provider | Responsibility |
|---|---|
| Discovery provider | Create candidates. |
| Chat provider | Emit chat signals. |
| Semantic provider | Emit semantic signals. |
| Vision provider | Emit vision signals. |
| Selector | Create clip decisions. |
| Upload provider | Perform an upload already requested. |

A provider may not perform the responsibility of another provider.

Capabilities are narrow, temporary, and purpose-specific. A provider does not receive broad authority over the studio. A provider should receive the smallest capability required to complete one action.

Examples: admit candidate, emit signal, create clip decision, upload clip.

A provider is not trusted because it has an identity. A provider is trusted only for the capability granted to it.

The studio runtime grants capabilities. Providers are not self-authorising. A provider receives capabilities from the studio for one operation only.

---

## Selection and cut rules

The selector builds candidates from the signals on hand.

The selector reads the annotated script. Gemini performs that read and returns at most five highlights. A semantic passage is matched to a contiguous run of transcript words. A heatmap peak, and a vision event, are each matched to the transcript words surrounding that time. A run is widened to neighboring words until its duration is as close to 60 seconds as word boundaries allow. A candidate that a passage, a peak, and a detection all point at is one candidate supported by each signal that pointed at it.

After that snap, a legal clip is 25 to 75 seconds inclusive, inside the probe duration, and on word boundaries. The clip start is the first selected word's start. The clip end is the last selected word's end. A run that cannot land in that range is dropped, whatever the signals or Gemini's highlight said.

Overlapping legal candidates are not both kept. The one supported by more signals stays. A tie keeps the earlier start. Rank never keeps two overlapping spans. Ordered by start, each next start is then greater than or equal to the previous end. At most five legal clips are kept, in the order Gemini returned them. A dropped highlight is not replaced from a moment Gemini did not return. Fewer than five is still a completed job when at least one file exists. Zero legal clips is a failed job, not a completed job with nothing in it.

ffmpeg cuts the source media on those word times. One mp4 per clip. The full-length burned-in caption file is not a clip and is not required for `COMPLETED`.

Gemini then watches each clip. It may move the start or the end so the frame does not crop a subject and the clip does not begin or end awkwardly. The moved span must stay on word boundaries, inside 25 to 75 seconds, inside the probe duration, and clear of the other clips. ffmpeg recuts that one file. A nudge that fails those rules leaves the original span and the original file.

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
5. **Script.** Gemini reads each listen clip through the Files API and returns the script, words only. The remote file is deleted after each clip. `GEMINI_API_KEY` comes from the environment.
6. **Align.** The aligner stamps clocks on those words against the wav. It drops seam duplicates by the absolute offset rule in the transcript record. The text is the checksum, not the key.
7. **Signals.** The semantic provider reads the transcript and emits meaning-based signals, with any clocks discarded. The chat provider builds a heatmap when a YouTube chat replay, a TwitchDownloader export, or a Kick chat replay is available. The vision provider samples the acquired file at 2 frames per second and records each detection as a timestamped event. That sampling does not overlap Whisper or ffmpeg.
8. **Select** at most five legal clips from the annotated script, by the selection and cut rules above. The transcript, not the signal, fixes each word span.
9. **Cut** one mp4 per legal clip into `render_{jobId}/clips/`.
10. **Frame.** Gemini reviews each clip and may nudge its ends. A legal nudge is recut. An illegal nudge leaves the file from step 9.

`workshop/transcribe.py` is not on this path. Landmarks and kinetic captions are not on this path.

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
- Uploads may be requested automatically only when studio policy says so. The default policy does not upload. An automatic request uses the same upload door, the same session file, and the same one-browser rule. It still requires the clip file to exist.

### Providers

A provider is one responsibility, not a separate API process, and not a decision maker. Discovery emits candidates. The chat provider, the semantic provider, and the vision provider emit signals. The upload provider posts a file it was already told to post. None of them chooses a clip. The selector decides clip spans. Admission decides which candidate becomes a job. One media worker still cuts one job at a time. Discovery does not overlap a cut, and it does not use the GPU. Vision sampling does not use the GPU while Whisper or ffmpeg holds it.

---

## Upload

Upload is an output adapter. It runs only against a clip whose file is already on disk. The till accepts the request and enqueues it. A worker opens the browser. The till does not.

**Session.** Each platform has one `storage_state` file on the operator's machine, outside the repo. The operator creates it by logging in once in a browser the operator is driving. The studio does not ask for a password, does not store a password, and does not log in by typing credentials. A missing or rejected session fails that upload with an error that names the platform. The studio exposes an alert for session decay so the operator knows manual re-authentication is required. The clip file stays.

**One browser.** Playwright, Python, job-scoped. The upload runs inside `async with async_playwright() as p:`. The worker loads that platform's `storage_state`, opens that platform's upload page, attaches the clip file, sets the caption to the clip's passage text, and submits. Leaving the block, including by an exception, closes the browser. The worker also handles `SIGINT` and `SIGTERM` by closing that browser before the process exits. A hard kill does not run those handlers. The browser is started in an OS job bound to the worker, so the kernel reaps it when the worker dies, including on that kill. One upload at a time. An always-on browser is not part of the studio.

**Platforms.** `youtube`, `instagram`, and `tiktok` are three adapters behind the same door and the same upload record. They differ only in the page they drive. Adding a platform is a new adapter, not a new job type.

**Result.** `uploaded` stores the public URL when the page exposes one. `failed` stores the error and leaves the mp4 where it was. A failed upload can be requested again. A second request while that platform is uploading is rejected.

**Not this adapter.** Multi-account rotation, fingerprint evasion, posting on behalf of anyone but the operator who saved the session, and treating a platform's upload page as the proof that the clip exists.

---

## Failure

| Situation | Record |
|---|---|
| Bad source at the door | No job row. |
| Acquisition, probe, Gemini, align, or ffmpeg fails | `FAILED` with a non-empty error. No clip is `COMPLETED`. |
| Transcript exists and zero clips are legal | `FAILED`. The error names that no clip survived the cut rules. |
| Vision log missing | That signal is absent. The job continues on the spines that exist. |
| Vision log unreadable | That signal fails only. The job continues. |
| Framing nudge is illegal | The clip keeps the span and file from the cut. |
| At least one clip file written | `COMPLETED`. Dropped passages are not rows. |
| Upload session missing or the page fails | That upload is `failed`. The job stays `COMPLETED`. |
| Worker crashes while `PROCESSING` | A background sweep periodically finds stale `PROCESSING` jobs and marks them `FAILED`. |

Disk cleanup of `render_{jobId}/` is best-effort. It is not a database transaction.

---

## User interface

The studio UI is built exclusively with FastAPI Jinja2 templates and HTMX.

One component renders a job from its ledger row. `GET /jobs/{id}` returns that HTML, so a page load is already the state the stream would have reached. `GET /jobs/{id}/events` swaps that same component through HTMX (`hx-ext="sse"`) as the row changes. The page and the stream do not keep two copies of the markup. There is no separate JavaScript build.

The frontend uses plain HTML and a classless CSS framework. React, Webpack, Node.js, and heavy client-side state management are out of scope.

---

## Security

Paths stay under the media root. A client-supplied path outside it never reaches ffmpeg.

ffmpeg, ffprobe, yt-dlp, and Streamlink are argument lists.

Script text is untrusted. A semantic provider's passages are untrusted, whichever technique produced them. A chat export is untrusted. A vision detection is untrusted. Aligner times are untrusted until `transcript_from_words`. Cut times come from the transcript after that check. A signal never supplies them. A framing nudge that leaves the word boundaries is discarded.

`GEMINI_API_KEY` and `storage_state` files are local secrets. They are not in git.

SQL values are bound parameters. The statement text is not built by joining a path or an id into the string.

---

## Out of scope

Node, a users table, more than one studio, account rotation, a Redis cluster, WebSocket, five services for one GPU, ranked and overlapping clips as two rules at once, a stealth uploader, and React or heavy frontend frameworks.
