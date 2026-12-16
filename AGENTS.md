# Agents

Read [`TOPOLOGY.md`](TOPOLOGY.md) before searching this tree. It names every package, what that package owns, and which folder to open next.

- [`SPEC.md`](SPEC.md) is the source of truth / finished product. It wins on system behaviour.
- [`README.md`](README.md) is the project overview.
- [`JOURNEY.md`](JOURNEY.md) is the historical build order (stage history and rationale). Not an operational spec.
- [`TOPOLOGY.md`](TOPOLOGY.md) is the folder map. [`tests/traceability.yml`](tests/traceability.yml) is behaviour governance; [`tests/corpus/`](tests/corpus/) is replay governance.
- The `README.md` inside a package lists the files in that folder.
- Proof from this directory: `python -m pytest tests -q`. GitHub Actions runs that same command against empty Postgres and Redis. The cook (ffmpeg, a sample show, provider keys) stays a local proof.
- Leave `_tmp_*`, `_tt_*`, `_tiktok_wire.py`, `out/`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.upload-config`, and `.sessions` alone. They are scratch, caches, or secrets.

Do not move responsibilities between packages.

Discovery owns candidates.
Workshop owns clipping.
Selector owns decisions.
Upload owns publishing.
Operator MCP owns inspection only.

When adding behaviour,
modify the owner package first.
