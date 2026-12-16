"""Composition root for the sync door.

``python -m sync --remote <rsync-dest> <mp4> [<mp4> ...]`` plans the batch
(mp4 + sibling listing.json) and runs rsync. It does not score the shelf,
does not write listings, and does not upload.

Remote is argv only — sync must not read ambient process env for destinations.
"""

from __future__ import annotations

import sys
from pathlib import Path

from config import env as envfile
from sync.handoff import SyncError, plan_batch, sync_batch


def main(argv: list[str] | None = None) -> int:
    envfile.load_env()
    args = list(argv) if argv is not None else []
    remote, mp4s = _parse_argv(args)
    if remote is None:
        print(
            "usage: python -m sync --remote <rsync-dest> <mp4> [<mp4> ...]",
            file=sys.stderr,
        )
        return 2
    try:
        batch = plan_batch(mp4s)
        sync_batch(batch, remote=remote)
    except (OSError, SyncError, ValueError, FileNotFoundError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def _parse_argv(args: list[str]) -> tuple[str | None, list[Path]]:
    if not args or args[0] != "--remote":
        return None, []
    if len(args) < 3:
        return None, []
    remote = args[1]
    mp4s = [Path(part) for part in args[2:]]
    if not remote.strip() or not mp4s:
        return None, []
    return remote, mp4s


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
