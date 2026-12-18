"""Observe the current shelf ranking from ledger facts. Does not publish."""

from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

import psycopg

from domain.clip import Clip
from domain.decision import Decision
from domain.job import JobStatus
from domain.shelf import ScoredClip, arrange_shelf
from ledger.inspect import fetch_job_updated_at, fetch_jobs_matching
from ledger.decisions import fetch_decisions

Connection = psycopg.Connection[Any]


def pick_winner(clips: Sequence[Clip], decisions: Sequence[Decision]) -> tuple[Clip, float]:
    """The clip whose paired decision scores highest; the first clip when none is scored."""
    winner, score = clips[0], 0.0
    for index, (clip, decision) in enumerate(zip(clips, decisions)):
        if index == 0 or decision.score > score:
            winner, score = clip, decision.score
    return winner, score


def list_shelf(
    conn: Connection,
    *,
    carry_older_than_hours: float | None = None,
) -> dict[str, object]:
    clips: list[ScoredClip] = []
    clocks: dict[str, datetime | None] = {}
    for job in fetch_jobs_matching(conn, status=JobStatus.COMPLETED.value):
        if not job.clips:
            continue
        decisions = fetch_decisions(conn, job.id)
        winner, score = pick_winner(job.clips, decisions)
        stamp = fetch_job_updated_at(conn, job.id)
        scored = ScoredClip(
            path=str(winner.path),
            score=score,
            held=False,
            stream=job.id,
        )
        clips.append(scored)
        clocks[scored.path] = stamp
    shelf = arrange_shelf(clips)
    carry = shelf.carry
    if carry_older_than_hours is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=float(carry_older_than_hours))
        carry = tuple(
            clip
            for clip in carry
            if (clocks.get(clip.path) is not None and clocks[clip.path] < cutoff)
        )
    return {
        "publish": tuple(_clip(clip, clocks.get(clip.path)) for clip in shelf.publish),
        "carry": tuple(_clip(clip, clocks.get(clip.path)) for clip in carry),
        "remove": tuple(_clip(clip, clocks.get(clip.path)) for clip in shelf.remove),
    }


def _clip(clip: ScoredClip, stamp: datetime | None) -> dict[str, object]:
    return {
        "path": clip.path,
        "score": clip.score,
        "held": clip.held,
        "stream": clip.stream,
        "job_updated_at": None if stamp is None else stamp.isoformat(),
    }
