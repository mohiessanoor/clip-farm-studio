# tests/cadence

Tick proofs. Production code: [`../../cadence/`](../../cadence/README.md). The crontab those ticks come from is [`../../ops/racknerd/cadence/`](../../ops/racknerd/cadence/README.md).

| File | Door |
| --- | --- |
| `test_scan.py` | Listed mp4s on `MEDIA_ROOT`, job and clip ids from the path. |
| `test_pick.py` | One eligible clip. Missing copy or listing is skipped. |
| `test_request.py` | POST hits the existing upload door. |
| `test_main.py` | CLI flags, including `--daily-cap`. |
| `test_crontab.py` | Example crontab: five a day, YouTube/Instagram spacing, TikTok named clocks. |
| `test_boundaries.py` | Cadence does not cook and does not open a second upload API. |
