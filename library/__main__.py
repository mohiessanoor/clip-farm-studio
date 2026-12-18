"""Composition root for the laptop library.

``python -m library sweep`` deletes unsuccessful clips older than ``REVIEW_DAYS``.
No Postgres.

``python -m library once`` sweeps, then reads completed jobs from the ledger,
arranges the shelf (one winner clip per job, highest decision score), and
copies publish winners to ``clips/successful/`` and the shelf's remove list to
``clips/unsuccessful/``. Carry clips are not copied. Cook trays are not moved.
It does not call the gateway, listing, sync, or upload.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row

from config import env as envfile
from domain.job import JobStatus
from domain.library import library_root, sweep_expired_unsuccessful
from domain.shelf import ScoredClip, arrange_shelf
from ledger.decisions import fetch_decisions
from ledger.inspect import fetch_jobs_matching
from library.place import place_shelf
from query.shelf import pick_winner


def main(argv: list[str] | None = None) -> int:
    envfile.load_env()
    command = argv[0] if argv else ""
    if command not in ("once", "sweep"):
        print("usage: python -m library once|sweep", file=sys.stderr)
        return 2
    root = library_root()
    now = datetime.now(timezone.utc)
    removed = sweep_expired_unsuccessful(root, now=now)
    print(f"swept {len(removed)} expired unsuccessful clip(s)")
    if command == "sweep":
        return 0
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        clips = completed_winners(conn)
    shelf = arrange_shelf(clips)
    placed = place_shelf(shelf, root)
    print(
        f"successful {len(placed.successful)}, unsuccessful {len(placed.unsuccessful)}, "
        f"carry {len(shelf.carry)} left in place, missing {len(placed.missing)}"
    )
    return 0


def completed_winners(conn) -> list[ScoredClip]:
    """One highest-scoring clip per completed job."""
    clips: list[ScoredClip] = []
    for job in fetch_jobs_matching(conn, status=JobStatus.COMPLETED.value):
        if not job.clips:
            continue
        decisions = fetch_decisions(conn, job.id)
        winner, score = pick_winner(job.clips, decisions)
        clips.append(ScoredClip(path=str(winner.path), score=score, held=False, stream=job.id))
    return clips


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
