# tests/ledger

Table proofs. Production code: [`../../ledger/`](../../ledger/README.md).

| File | Door |
| --- | --- |
| `test_signal_ledger.py` | Signal rows for one job. |
| `test_decision_ledger.py` | Decision rows, including the reason. |
| `test_candidate_ledger.py` | A candidate row is not a job row. |
| `test_cost_ledger.py` | Cost rows. Unknown units are not zero. |
| `test_trigram_search.py` | `ledger/inspect.py` search. SELECT only. |
