# ops

How the two machines are started. No domain rules live here.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md).

| Folder | Owns |
| --- | --- |
| [`desktop/`](desktop/README.md) | Windows shortcut and launcher for `python -m ui`. |
| [`racknerd/`](racknerd/README.md) | VPS layout: host Postgres and Redis, Docker till and upload worker, cadence crontab. |
| [`review/`](review/README.md) | Reviewer demo: till, book, and seeded jobs. No cook. |

Laptop Compose (Postgres and Redis as containers, plus the cook worker) is `compose.yaml` at the repo root. That file is not the RackNerd layout. Reviewers use `compose.review.yaml`.
