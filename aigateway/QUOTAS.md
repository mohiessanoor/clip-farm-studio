# Provider quotas and unit prices

Reference card for script ears and other gateway models. Estimates in code read `aigateway/quotas.py`, which must stay aligned with this file. Vendor pages win when they disagree. Free tiers reset on the vendor's clock (Workers AI at 00:00 UTC).

Stage 7 eval must report these fields per call: provider, model, billed units, estimated USD, HTTP status / 429 count, and whether that ear won or failed the tile.

## Script ears (word script)

| Ear name in studio | Model id | Billable unit | List rate (USD) | Free / daily quota | Notes |
| --- | --- | --- | --- | --- | --- |
| `workers-ai whisper-large-v3-turbo` | `@cf/openai/whisper-large-v3-turbo` | audio minute → Neurons (~46.63 / min) | ~$0.000513 / audio min (Neurons at $0.011 / 1k after free) | **10,000 Neurons / day** on Workers Free and Paid | 429 when the daily Neuron allocation is spent. One HTTP call per listen tile attempt (retries count). |
| `assemblyai universal-2` | `universal-2` | audio hour | **$0.15 / hour** ($0.0025 / min) | Account free credits (vendor; not a fixed Neuron pool) | Upload + create + poll are separate HTTP calls; bill is on audio duration, not poll count. |
| `gemini-2.5-flash` | `gemini-2.5-flash` | input / output tokens | See Google AI list price for Flash | Google free-tier RPM / daily caps (project-dependent) | 429 / RESOURCE_EXHAUSTED on rate or quota. Usage may appear on the reply. |
| `deepseek` (ASR) | DeepSeek speech-to-text | audio (vendor unit) | See DeepSeek ASR list price | Account / plan quota | Last ear. Hears short wav chunks, not the full 10-minute FLAC. One call per chunk. |

## Other gateway models (signals / frame / chat)

| Route use | Model id | Billable unit | Notes |
| --- | --- | --- | --- |
| Semantic (Gemini) | `gemini-3.1-flash-lite` (preferred) | tokens | Batch preferred; generateContent fallback on `FAILED_PRECONDITION`. |
| Chat (DeepSeek → Gemini) | `deepseek-flash`, then `gemini-2.5-flash-lite` | tokens | Busy DeepSeek falls through to Gemini lite. |
| Vision describe | `qwen/qwen3-vl-8b-instruct` (OpenRouter) | tokens | At most 40 gated frames / job. |
| Framing | `gemini-2.5-flash` | tokens + media | Watches each cut clip. |

## Studio call shape (script)

- One listen tile → ears in order until one returns words.
- Each ear API try: one attempt, then three retries (1s, 2s, 4s), then the next ear.
- A **429** is a rate/quota refusal. It is recorded even when the next ear succeeds.
- The cook tray writes `script_telemetry.json` with per-tile winners, failures, call counts, 429s, and estimated USD. Stage 7 copies those rows into the Postgres cost ledger.

## Sources (check when rates drift)

- Cloudflare Workers AI pricing / Whisper Large v3 Turbo model page
- AssemblyAI pricing (Universal-2 pre-recorded)
- Google AI Gemini pricing
- DeepSeek API pricing
