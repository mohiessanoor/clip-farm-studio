# discovery

Candidates in. A job exists only after admission, through the same filing rule as `POST /jobs`.

`python -m discovery` does not look. `python -m discovery once` looks once. Discovery is not scheduled. `loop.py` is the gate kept for a later clock.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/discovery/`](../tests/discovery/README.md). Replay: [`../tests/corpus/`](../tests/corpus/README.md).

This package owns its HTTP clients. `aigateway` does not speak YouTube Data, Twitch Helix, or Kick.

| File | Owns |
| --- | --- |
| `__init__.py` | Package marker. |
| `__main__.py` | Composition root. Loads `.env`, then one look when asked. |
| `poll.py` | One look: live lists and popular-VOD lists, then judgement. |
| `youtube.py` | YouTube Data API. Live search, concurrent viewers, completed broadcasts as VOD. |
| `twitch.py` | Twitch Helix. |
| `kick.py` | Kick public live list. No VOD list. |
| `errors.py` | Platform failures as a domain error. The message never carries a token. |
| `taste.py` | What this tenancy wants. The lists are the tenancy's choice. |
| `evaluate.py` | Worth a job? English, a minimum count, religious titles passed unless the text is clearly entertainment. |
| `window.py` | Search horizon. 48 hours. The shelf has its own clock. |
| `seats.py` | Three live seats and three VOD seats, at most two per platform in each kind. |
| `admit.py` | Promote a worthy candidate through `rail.admit`. |
| `loop.py` | Future schedule hook. Today's look is the operator. |

A short English sample runs before a full capture (`workshop/sample.py`). The same show on two platforms is cooked once. YouTube sample and acquire go through `workshop/ytdlp.py`.
