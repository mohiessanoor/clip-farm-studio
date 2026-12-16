# Replay corpus

Deterministic JSON fixtures for clip-farm-studio behavioural doors. Studio map: [`../../TOPOLOGY.md`](../../TOPOLOGY.md). Suite index: [`../README.md`](../README.md).

## Layout

- `inputs/` — scenario JSON (structured data only; no binaries)
- `expected/` — expected outcomes for the same basename
- `replay_runner.py` — loads a fixture, runs the named scenario, compares

## Rules

- Expected outputs are hand-authored. The runner never writes or updates them.
- Only fields listed in `normalize` on a fixture are stripped before compare.
- Any unexpected diff fails the replay.

## Scenarios

Registered in `replay_runner.SCENARIOS` (name → runner). Add a function and a dict entry to grow the corpus.

| Scenario | Door |
|---|---|
| `seats_for_look` | Discovery seat allocation |
| `admit_gate` | Candidate admission gate (non-worthy refused) |
| `next_spare` | Failed-stream replacement spare pick |
| `arrange_shelf` | Shelf ranking / one-clip-per-stream |
