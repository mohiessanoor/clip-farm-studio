# sync

Stage 6, second proof. Copy the day's five (mp4 + `listing.json`) to the disk the upload worker may read, then delete the laptop copies that landed.

`python -m sync --remote <rsync-dest> <mp4> ...` is a composition root. rsync is an argument list with `safe_subprocess_env()`. A missing listing refuses that clip. On Windows, argv sources are spelled as MSYS mounts (`C:/Users/...` → `/c/Users/...`) so rsync does not treat the drive letter as a remote host. Connection closure (rsync exit 12 / "connection unexpectedly closed") waits five minutes and retries until the batch lands; other rsync failures still fail immediately. This door does not recut and does not rewrite listing copy.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/sync/`](../tests/sync/README.md).

| File | Owns |
| --- | --- |
| `__init__.py` | Re-exports `plan_batch`, `rsync_argv`, `sync_batch`. |
| `handoff.py` | Plan the batch, build the argv, run rsync, drop laptop copies after they land. |
| `__main__.py` | CLI. Loads `.env`, then hands off. |
