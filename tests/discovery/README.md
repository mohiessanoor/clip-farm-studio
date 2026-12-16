# tests/discovery

Look proofs. Production code: [`../../discovery/`](../../discovery/README.md). Seat, admission, spare, and shelf replay also live in [`../corpus/`](../corpus/README.md).

| File | Door |
| --- | --- |
| `test_youtube.py`, `test_twitch.py`, `test_kick.py` | One platform's list. |
| `test_taste.py`, `test_evaluate.py` | What this tenancy keeps and what it passes. |
| `test_window.py` | 48-hour search horizon, separate from the shelf clock. |
| `test_seats.py` | Three live, three VOD, at most two per platform. |
| `test_poll.py` | One look. |
| `test_main.py` | `python -m discovery` does not look by itself. |
| `test_cadence.py` | Discovery is not on a schedule. |
| `test_boundaries.py` | This package does not import the cook or `aigateway`. |
