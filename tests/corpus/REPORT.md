# Behavioural governance report (clip-farm-studio)

| Metric | Count |
|---|---|
| FR | 18 |
| INV | 6 |
| IMP | 9 |
| Replay fixtures | 5 |

## Replay fixtures

1. `seat_allocation` — discovery seat allocation  
2. `candidate_admission` — admission gate (non-worthy refused)  
3. `failed_stream_replacement` — next spare after a failed cook  
4. `shelf_ranking` — publish / carry / remove  
5. `one_clip_per_stream` — one winner per stream  

## Uncovered (SPEC behaviours not in this FR/INV/IMP set)

These remain outside the initial Clip Farm coverage slice:

- Listing door (`listing.json` before sync)
- Sync / Tailscale / rsync / RackNerd layout
- Upload cadence and per-platform publishers
- Vision Qwen gate and `aigateway` routes
- Exhaustion-triggered discovery (look only when the day's five are gone)
- Provider list shaping (Helix games, YouTube categories, Kick live-only) as separate FRs
- Workshop cook order, legal clips, sample-language refuse
- Desktop till / OpenClaw UI

Production behaviour was not changed. Traceability lives in `tests/traceability.yml`; replay lives under `tests/corpus/`.
