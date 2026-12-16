"""Candidate read model. Explains state; does not admit."""

from datetime import datetime
from typing import Any

import psycopg

from domain.candidate import Candidate
from ledger.inspect import search_candidates as fetch_matching_candidates

Connection = psycopg.Connection[Any]


def search_candidates(
    conn: Connection,
    *,
    creator: str | None = None,
    candidate_id: str | None = None,
    state: str | None = None,
    needle: str | None = None,
) -> tuple[dict[str, object], ...]:
    return tuple(
        candidate_record(row)
        for row in fetch_matching_candidates(
            conn,
            creator=creator,
            candidate_id=candidate_id,
            state=state,
            needle=needle,
        )
    )


def candidate_record(candidate: Candidate) -> dict[str, object]:
    return {
        "id": candidate.id,
        "platform": candidate.platform.value,
        "url": candidate.url,
        "title": candidate.title,
        "creator": candidate.creator,
        "discovered_at": _iso(candidate.discovered_at),
        "viewer_count": candidate.viewer_count,
        "state": candidate.state.value,
        "kind": candidate.kind.value,
        "job_id": candidate.job_id,
        "language": candidate.language,
        "started_at": _iso(candidate.started_at),
    }


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()
