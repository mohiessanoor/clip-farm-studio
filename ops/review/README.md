# review

A public clone can open the till without vendor keys, YOLO weights, or a sample show.

```bash
docker compose -f compose.review.yaml up --build
```

Then open `http://127.0.0.1:8003`.

This stack is Postgres, Redis, the till, and a seeded book. There is no cook worker. QUERY falls back to inspect HTML when local Qwen is absent. A pasted link can be confirmed; the job stays `PENDING` because nothing is cooking.

Laptop cook Compose remains [`../../compose.yaml`](../../compose.yaml).
