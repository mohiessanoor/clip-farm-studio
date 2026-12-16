# tests/rail

Filing a ticket. Production code: [`../../rail/`](../../rail/README.md).

| File | Door |
| --- | --- |
| `test_admit.py` | `file_job` writes `PENDING` and hangs the RQ id. The till and discovery share this function. |

Worker, sweep, and queue behaviour that is visible through HTTP is proved in [`../door/`](../door/README.md).
