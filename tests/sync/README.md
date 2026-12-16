# tests/sync

Handoff proofs. Production code: [`../../sync/`](../../sync/README.md).

| File | Door |
| --- | --- |
| `test_sync.py` | Plan, rsync argv, scrubbed env, laptop copies dropped after land, missing listing refused, connection-closure retries. |
| `test_main.py` | CLI composition root. |
| `test_boundaries.py` | Sync does not recut and does not call the publishers. |
