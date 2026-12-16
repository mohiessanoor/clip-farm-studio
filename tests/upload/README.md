# tests/upload

Publisher proofs that do not need a live platform. Production code: [`../../upload/`](../../upload/README.md). The posting rule is [`../../compliance/README.md`](../../compliance/README.md).

| File | Door |
| --- | --- |
| `test_listing_required.py` | A clip with no `listing.json` is not posted. |

Worker-side upload behaviour is also in `tests/workshop/test_upload.py` and `tests/door/test_upload.py`.
