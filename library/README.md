# library

Composition root for the laptop library (`clip farm videos/`). Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: `../tests/library/`.

| File | Owns |
| --- | --- |
| `__main__.py` | `python -m library once` (sweep, read completed jobs, arrange shelf, place) and `python -m library sweep` (sweep only, no Postgres). Loads env here only. |
| `place.py` | Copies `shelf.publish` to `clips/successful/<stem>/` and `shelf.remove` to `clips/unsuccessful/<stem>/`. |

Behaviour: copies, never moves cook trays. Carry clips stay in their tray and are not copied anywhere. Copies get a fresh mtime; `sweep_expired_unsuccessful` (in `domain/library.py`) deletes unsuccessful entries older than `REVIEW_DAYS`. No gateway, listing, sync, or upload calls.
