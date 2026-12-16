# door

The till. FastAPI. Entry: `uvicorn door.main:app`.

It mints a `PENDING` job, files it, hangs the id on Redis queue `studio`, serves one HTML page, and forwards SSE. An upload POST enqueues Redis queue `studio-upload`. The till does not cook and does not open a browser.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/door/`](../tests/door/README.md).

| File | Owns |
| --- | --- |
| `main.py` | Process entry. Re-exports `app`. |
| `api.py` | App factory. Wires health, jobs, uploads, and the page. |
| `health.py` | `GET /health`. |
| `jobs.py` | `POST /jobs`, `GET /jobs/{id}`, `GET /jobs/{id}/events`, `GET /watch/events`. |
| `uploads.py` | `POST /jobs/{id}/clips/{clipId}/upload`. |
| `page.py` | The one Jinja page. Template: `ui/templates/index.html`. |
| `search.py` | Search bar. OpenClaw classifies. Confirm gates stay in charge. |

Routes reject extra fields. A path outside the media root, or a URL that is not http(s), is rejected before a row exists.
