# aigateway

Vendor clients for the workshop providers. Authentication, SDK construction, HTTP, JSON extraction, response decoding. Callers pass the route, the model, the payload, and a scoped credential.

This package does not choose a model, write a prompt, set a signal weight, or read `os.environ`. YOLO stays in `workshop/yolo.py`. Platform publishers stay in `upload/`. Discovery HTTP stays in `discovery/`.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Rates: [`QUOTAS.md`](QUOTAS.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Public entry. Providers call `exchange`. |
| `routes.py` | Switchboard: one route name in, one vendor call out. |
| `gemini.py` | Gemini generate and batch. |
| `deepseek.py` | DeepSeek chat and speech. |
| `openrouter.py` | OpenRouter chat completions. Vision policy (which frames to name) stays in `workshop/vision.py`. |
| `assemblyai.py` | AssemblyAI. |
| `workers_ai.py` | Cloudflare Workers AI. |
| `quotas.py` | Machine rates behind `QUOTAS.md`. An estimate is not an invoice. |
