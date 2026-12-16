# tests/workshop

Cook-step proofs. Production code: [`../../workshop/`](../../workshop/README.md).

| Group | Files |
| --- | --- |
| Tray, probe, prepare | `test_tray.py`, `test_probe.py`, `test_prepare.py` |
| Acquire and yt-dlp | `test_acquire.py`, `test_ytdlp.py`, `test_sample.py` |
| Script ears and telemetry | `test_script.py`, `test_script_wire.py`, `test_script_telemetry.py`, `test_quotas.py` |
| Align, spans, captions | `test_align.py`, `test_spans.py`, `test_captions.py` |
| Chat | `test_chat.py`, `test_chat_export.py` |
| Semantic and select | `test_semantic.py`, `test_select.py` |
| Vision | `test_yolo.py`, `test_vision.py`, `test_vision_gate.py`, `test_openrouter.py`, `test_annotated.py` |
| Cut, frame, banner | `test_cut.py`, `test_framing.py`, `test_banner.py`, `test_render.py`, `test_tighten.py` |
| Gateway boundary | `test_aigateway.py`, `test_aigateway_edges.py` |
| Upload from the worker side | `test_upload.py` |

`test_vision_gate.py` fails while every YOLO hit still POSTs. The gate is 40 posts, spread, at least 15 seconds apart.
