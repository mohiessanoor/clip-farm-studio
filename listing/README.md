# listing

Stage 6, first proof. After the shelf names the five that go up, and before sync, each of those five gets a `listing.json` beside the mp4.

Title, description, hashtags. Description may use an **injected local Qwen** rewrite (fail-open to spoken + footer). Hashtags stay channel allowlist + capped tokens from spoken text (no `#` stored). Unsuccessful clips get no listing and no Qwen call. A missing listing blocks sync and upload.

This package does not call `aigateway` and does not import `httpx`.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/listing/`](../tests/listing/README.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Re-exports `Listing`, `build_listing`, `read_listing`, `require_listing`, `write_listing`. |
| `pack.py` | Build listing; optional `qwen_client`; `BatchClip` / `write_batch_listings` (5-call cap). |
| `description.py` | Prompt, sanitize, rewrite + fallback telemetry. |
| `topics.py` | Local tokenize, drop stopwords, first-seen order. |
| `channels.py` | Per-instance allowlists. |
