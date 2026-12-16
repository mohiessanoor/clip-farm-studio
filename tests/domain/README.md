# tests/domain

Type proofs. No database and no ffmpeg. Production types: [`../../domain/`](../../domain/README.md).

| File | Door |
| --- | --- |
| `test_job.py` | Closed status and `current_step`. |
| `test_source.py` | Path under the media root, http(s) URL. |
| `test_clips.py` | A clip has a playable span. |
| `test_signal.py` | A signal is evidence, not a cut. |
| `test_candidate.py` | A candidate is not a job. |
| `test_shelf.py` | One clip per stream, five up, the rest wait or review. |
| `test_library.py` | `clip farm videos/` paths. |
| `test_upload.py` | One attempt per platform. |
| `test_cost.py` | Unknown units stay unknown. |
