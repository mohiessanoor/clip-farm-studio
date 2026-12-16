# tests/eval

Harness proofs. Production code: [`../../eval/`](../../eval/README.md). Sample telemetry is in `data/`. Real stream media stays off git.

| File | Door |
| --- | --- |
| `test_fixtures.py` | Catalog loads. Duration stays inside the probe cap. |
| `test_ingest_script.py` | `script_telemetry.json` becomes cost rows. |
| `test_ingest_seam.py` | `seam_telemetry.json`. |
| `test_ingest_decisions.py` | `decisions.json`, score and reason kept. |
| `test_harness.py` | A run measures. It does not upload. |
| `test_score.py` | IoU, Recall@5, one-to-one matching, cap 5, empty gold is `None` recall, missing labels/decisions named errors. |
| `test_boundaries.py` | Eval does not import a publisher, a vendor SDK, or `aigateway.quotas`. Ingest writes the cost ledger only. The till does not insert cost rows. |

`data/` holds `fixtures_catalog.json`, `script_telemetry_sample.json`, `seam_telemetry_sample.json`, `decisions_sample.json`, and `labels_sample.json`.
