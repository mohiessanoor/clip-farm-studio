# config

Scoped credentials and the one place the process environment is read.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/config/`](../tests/config/README.md).

| File | Owns |
| --- | --- |
| `env.py` | `load_env()` reads `clip-farm-studio/.env`. An existing process variable wins. |
| `credentials.py` | Frozen dataclasses, one per responsibility: `ScriptCredentials`, `SemanticCredentials`, `ChatCredentials`, `VisionCredentials`, `FramingCredentials`, `RenderCredentials`, `WorkerCredentials`, `RailCredentials`, plus `YouTubeCredentials`, `YouTubeDataCredentials`, `TwitchCredentials`, `KickCredentials`, `InstagramCredentials`, `TikTokCredentials`. Secret fields use `field(repr=False)`. |
| `loader.py` | Pops each secret with `os.environ.pop` at a composition root. Builds `safe_subprocess_env()` (`PATH`, `HOME`, `TMPDIR`, `USERPROFILE`, `SYSTEMROOT`). |
| `__init__.py` | Package marker. |

`load_env()` is called from `workshop/__main__.py`, `rail/__main__.py`, `discovery/__main__.py`, and `sync/__main__.py`. Provider modules receive the dataclass. They do not import `config.env`.

There is no global `Settings` object and no users table.
