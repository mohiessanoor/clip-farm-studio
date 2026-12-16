# workshop

The cook. One local file becomes several clips. `render.py` is the walk. The worker in `rail/` calls it. `python -m workshop <media-file>` runs it once from the CLI and is a composition root (`config.env.load_env()`).

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/workshop/`](../tests/workshop/README.md).

Provider modules call `aigateway` with a route, a model, a payload, and a scoped credential. They do not construct `genai.Client` or the other vendor SDKs, and they do not read `os.environ`.

| File | Owns |
| --- | --- |
| `render.py` | The walk: probe, extract, script, align, signals, select, cut, frame. |
| `tray.py` | Job folder `render_{stream}_{jobId}/` under the scratch root. |
| `acquire.py` | A URL becomes one local file before the probe. |
| `ytdlp.py` | How yt-dlp names a failure, and where YouTube cookies and JS runtimes are attached. |
| `export_youtube_cookies.py` | Hand export of YouTube cookies into `.upload-config/youtube-cookies.txt`. Chrome DPAPI is not pulled in-process. |
| `sample.py` | A short English speech sample before the hour is spent. |
| `probe.py` | ffprobe into one probe label. |
| `extract.py` | 16 kHz mono wav (≤ 4 h) and 10-minute flac listen clips. |
| `script.py` | Words for one listen clip. Four ears, Workers AI first. Clocks in a reply are discarded. |
| `align.py` | Forced align. The aligner owns the clocks. English only. |
| `transcript.py` | Checked transcript on disk. The word type lives in `domain/transcript.py`. |
| `transcribe.py` | Whisper as a stand-in author. Off the happy path. |
| `spans.py` | Pack words into legal 50–75 s spans. Nothing is cut here. |
| `semantic.py` | Passages plus a reason. No cut times. |
| `chat.py` | Chat heatmap from a log. A missing log does not fail the job. |
| `chat_export.py` | YouTube, Twitch, or Kick export into a line log. |
| `select.py` | Score legal spans. The only chooser of a cut. |
| `vision.py` | After select: YOLO on kept windows, then at most 40 Qwen posts, ≥ 15 s apart. |
| `yolo.py` | Local detector clock. ffmpeg seeks. ultralytics names nothing here. |
| `openrouter.py` | Vision JSONL handed to the gateway. The HTTP route is `aigateway/openrouter.py`. |
| `annotated.py` | Transcript, chat peaks, and vision labels on one clock. Not a cut list. |
| `cut.py` | One mp4 per kept span. |
| `frame.py` | Nudge the ends of a clip that already exists. Lands on a word boundary. |
| `captions.py` | Simple SRT burn-in. Not kinetic `.ass`. |
| `polish.py` | auto-editor and the drawtext hook. The transcript still owns the clocks. |
| `__main__.py` | CLI composition root. |

`__init__.py` is empty.
