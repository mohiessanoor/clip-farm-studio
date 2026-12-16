# tests/racknerd

Layout contract. There is no `racknerd` Python package. The files under test are [`../../ops/racknerd/`](../../ops/racknerd/README.md).

| File | Door |
| --- | --- |
| `test_layout.py` | One host Postgres, one host Redis, channel databases and Redis indexes, Docker only for the till and the upload worker. |
| `test_boundaries.py` | RackNerd Compose does not start Postgres, Redis, or the cook worker. |
