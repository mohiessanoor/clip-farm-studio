# eval

Stage 7. Measure a cook, or an existing tray. Ingest `script_telemetry.json`, `seam_telemetry.json`, and `decisions.json` into the cost ledger. Score frozen `decisions.json` against operator `clip_labels` (Recall@5, IoU ≥ 0.5).

The cook already wrote the cost figures (the rate card those figures came from is `aigateway/QUOTAS.md`). Ingest copies them. It does not reprice, and it does not import `aigateway`. Scoring does not recook or retune the selector. This package does not upload. Real fixture media stays on disk, off git. The catalog and the small JSON samples live under `tests/eval/`.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/eval/`](../tests/eval/README.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Package marker. |
| `fixtures.py` | Local fixture catalog. Duration stays inside the probe cap. |
| `ingest.py` | Copy tray telemetry into `ledger/cost.py`. |
| `harness.py` | Run the measurement for a cook or a tray that already exists. Writes `eval_reports` for the search bar. |
| `labels.py` | Load operator `clip_labels` JSON. Empty windows are legal. A missing file is `LabelError`. |
| `score.py` | IoU and Recall@5 against frozen decisions. Cap 5. No gold → recall is `None`. |
