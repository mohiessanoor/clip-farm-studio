# rail

The conveyor. The till and discovery file a ticket. One worker process takes it. Redis holds the queue and the SSE shouts. Postgres holds the history.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/rail/`](../tests/rail/README.md) and the till tests in `tests/door/`.

| File | Owns |
| --- | --- |
| `__init__.py` | Re-exports `file_job` and `RailUnreachable`. |
| `admit.py` | File one `PENDING` job and hang its ticket. The till and discovery both call this. |
| `queue.py` | Cook queue `studio`. Upload queue `studio-upload`. JSON serializer. |
| `worker.py` | `cook`, `run`, and `upload_run`. Writes signals, decisions, clips, and uploads. |
| `events.py` | Publish "the row changed". A missed shout does not change the row. |
| `sweep.py` | `PROCESSING` jobs whose worker died become `FAILED`. |
| `__main__.py` | Composition root. `python -m rail` listens to `studio`. `python -m rail upload` listens to `studio-upload`. One job at a time on whichever queue that process took. |

Whisper and ffmpeg do not overlap. Upload does not overlap a cut on the same machine.
