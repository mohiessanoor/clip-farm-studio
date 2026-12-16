# tests/door

Till proofs. Production code: [`../../door/`](../../door/README.md). Several of these also hold the rail, because the HTTP process is what the test can see.

| File | Door |
| --- | --- |
| `test_door.py` | `POST /jobs`, `GET /jobs/{id}`, path and URL rejection. |
| `test_admission.py` | Waiting-job cap. |
| `test_pool.py` | The till's connection pool returns every connection and stays under its cap. |
| `test_rail.py` | A valid POST enqueues the job id. A rejected body enqueues nothing. Redis down leaves no pending row. |
| `test_worker.py` | A missing media file is recorded `FAILED`. |
| `test_sweep.py` | A stale `PROCESSING` job becomes `FAILED`. A recent one is left alone. |
| `test_window.py` | SSE: a listener hears the failure, and a late listener still reads the row. |
| `test_upload.py` | Upload POST does not open a browser. A second upload while one is uploading is rejected. |
| `test_search.py` | Search bar: confirm before admit or sync, WATCH returns an SSE fragment, QUERY reads, clear empties the surface and watch still works after, page script drops stuck searching. |
| `test_architecture.py` | The API process does not load a cooking module. The image copies the packages those processes import. Uploads ride `studio-upload`, not `studio`. |
