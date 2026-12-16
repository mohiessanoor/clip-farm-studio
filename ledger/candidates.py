"""The candidate book. A row here is not a job."""

from datetime import datetime
from typing import Any

import psycopg

from domain.candidate import Candidate, CandidateKind, CandidateState, Platform

Connection = psycopg.Connection[Any]


def ensure_candidates(conn: Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS discovery_candidates (
            id TEXT PRIMARY KEY,
            platform TEXT NOT NULL CHECK (platform IN ('twitch', 'youtube', 'kick')),
            source_url TEXT NOT NULL,
            title TEXT NOT NULL,
            creator TEXT NOT NULL,
            discovered_at TIMESTAMPTZ NOT NULL,
            viewer_count INTEGER,
            language TEXT,
            kind TEXT NOT NULL CHECK (kind IN ('live', 'vod')),
            state TEXT NOT NULL CHECK (state IN ('found', 'worthy', 'passed', 'admitted')),
            job_id TEXT REFERENCES jobs (id),
            started_at TIMESTAMPTZ,
            UNIQUE (platform, source_url)
        )
        """
    )
    # A book created when only Twitch was legal still has the old check. Replace it.
    conn.execute(
        "ALTER TABLE discovery_candidates DROP CONSTRAINT IF EXISTS discovery_candidates_platform_check"
    )
    conn.execute(
        """
        ALTER TABLE discovery_candidates
        ADD CONSTRAINT discovery_candidates_platform_check
        CHECK (platform IN ('twitch', 'youtube', 'kick'))
        """
    )
    conn.execute("ALTER TABLE discovery_candidates ADD COLUMN IF NOT EXISTS language TEXT")
    conn.execute("ALTER TABLE discovery_candidates ADD COLUMN IF NOT EXISTS kind TEXT")
    conn.execute("ALTER TABLE discovery_candidates ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ")
    conn.execute(
        """
        UPDATE discovery_candidates
        SET kind = CASE
            WHEN position('/videos/' in source_url) > 0 THEN 'vod'
            ELSE 'live'
        END
        WHERE kind IS NULL OR kind NOT IN ('live', 'vod')
        """
    )
    conn.execute(
        "ALTER TABLE discovery_candidates DROP CONSTRAINT IF EXISTS discovery_candidates_kind_check"
    )
    conn.execute(
        """
        ALTER TABLE discovery_candidates
        ADD CONSTRAINT discovery_candidates_kind_check
        CHECK (kind IN ('live', 'vod'))
        """
    )
    conn.execute("ALTER TABLE discovery_candidates ALTER COLUMN kind SET NOT NULL")


def save_candidate(
    conn: Connection,
    candidate: Candidate,
    *,
    reopen_admitted_before: datetime | None = None,
) -> Candidate:
    """Insert a new find, or reopen a live channel URL for a later look.

    Twitch and Kick live rows reuse one permanent channel URL. A prior WORTHY or
    PASSED row must be refreshed to FOUND so evaluate runs again. An ADMITTED row
    stays locked while its discovered_at is still on or after ``reopen_admitted_before``
    (the search-horizon floor); older ADMITTED rows reopen the same way.
    """
    existing = fetch_candidate(conn, candidate.platform, candidate.url)
    if existing is None:
        conn.execute(
            """
            INSERT INTO discovery_candidates (
                id, platform, source_url, title, creator, discovered_at, viewer_count,
                language, kind, state, job_id, started_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                candidate.id,
                candidate.platform.value,
                candidate.url,
                candidate.title,
                candidate.creator,
                candidate.discovered_at,
                candidate.viewer_count,
                candidate.language,
                candidate.kind.value,
                candidate.state.value,
                candidate.job_id,
                candidate.started_at,
            ),
        )
        conn.commit()
        stored = fetch_candidate(conn, candidate.platform, candidate.url)
        if stored is None:
            raise RuntimeError(f"candidate {candidate.url} is not in the ledger")
        return stored

    if existing.state is CandidateState.ADMITTED and (
        reopen_admitted_before is None
        or existing.discovered_at >= reopen_admitted_before
    ):
        return existing

    # Keep the row id. Clear job_id so a reopened channel is not still "admitted".
    conn.execute(
        """
        UPDATE discovery_candidates
        SET title = %s,
            creator = %s,
            discovered_at = %s,
            viewer_count = %s,
            language = %s,
            kind = %s,
            state = %s,
            job_id = NULL,
            started_at = %s
        WHERE platform = %s AND source_url = %s
        """,
        (
            candidate.title,
            candidate.creator,
            candidate.discovered_at,
            candidate.viewer_count,
            candidate.language,
            candidate.kind.value,
            CandidateState.FOUND.value,
            candidate.started_at,
            candidate.platform.value,
            candidate.url,
        ),
    )
    conn.commit()
    stored = fetch_candidate(conn, candidate.platform, candidate.url)
    if stored is None:
        raise RuntimeError(f"candidate {candidate.url} is not in the ledger")
    return stored


def mark_candidate(conn: Connection, candidate: Candidate) -> None:
    updated = conn.execute(
        """
        UPDATE discovery_candidates
        SET state = %s, viewer_count = %s, job_id = %s
        WHERE id = %s
        """,
        (candidate.state.value, candidate.viewer_count, candidate.job_id, candidate.id),
    )
    conn.commit()
    if updated.rowcount != 1:
        raise RuntimeError(f"candidate {candidate.id} is not in the ledger")


def fetch_candidate_by_job(conn: Connection, job_id: str) -> Candidate | None:
    """The candidate this job was admitted from. None when the job was not discovered."""
    row = conn.execute(
        """
        SELECT id, platform, source_url, title, creator, discovered_at, viewer_count,
               language, kind, state, job_id, started_at
        FROM discovery_candidates
        WHERE job_id = %s
        """,
        (job_id,),
    ).fetchone()
    if row is None:
        return None
    return _from_row(row)


def known_source_urls(conn: Connection) -> frozenset[str]:
    """Every URL already on the book. A later look must not spend a seat on one."""
    rows = conn.execute("SELECT source_url FROM discovery_candidates").fetchall()
    return frozenset(row["source_url"] for row in rows)


def recent_admitted(conn: Connection, since: datetime) -> tuple[Candidate, ...]:
    """Admitted shows since the search floor. A second URL of the same show is blocked."""
    rows = conn.execute(
        """
        SELECT id, platform, source_url, title, creator, discovered_at, viewer_count,
               language, kind, state, job_id, started_at
        FROM discovery_candidates
        WHERE state = 'admitted' AND discovered_at >= %s
        """,
        (since,),
    ).fetchall()
    return tuple(_from_row(row) for row in rows)


def admitted_in_look(conn: Connection, discovered_at: datetime) -> tuple[Candidate, ...]:
    """Every seat this look already filed, failed cooks included."""
    rows = conn.execute(
        """
        SELECT id, platform, source_url, title, creator, discovered_at, viewer_count,
               language, kind, state, job_id, started_at
        FROM discovery_candidates
        WHERE discovered_at = %s AND state = 'admitted'
        """,
        (discovered_at,),
    ).fetchall()
    return tuple(_from_row(row) for row in rows)


def seated_in_look(conn: Connection, discovered_at: datetime, kind: CandidateKind) -> tuple[Candidate, ...]:
    """Seats of this kind whose cook did not fail. They count toward the platform cap."""
    rows = conn.execute(
        """
        SELECT candidate.id, candidate.platform, candidate.source_url, candidate.title,
               candidate.creator, candidate.discovered_at, candidate.viewer_count,
               candidate.language, candidate.kind, candidate.state, candidate.job_id,
               candidate.started_at
        FROM discovery_candidates AS candidate
        JOIN jobs ON jobs.id = candidate.job_id
        WHERE candidate.discovered_at = %s
          AND candidate.kind = %s
          AND candidate.state = 'admitted'
          AND jobs.status <> 'FAILED'
        """,
        (discovered_at, kind.value),
    ).fetchall()
    return tuple(_from_row(row) for row in rows)


def worthy_in_look(
    conn: Connection,
    discovered_at: datetime,
    kind: CandidateKind,
) -> tuple[Candidate, ...]:
    """Spares of this kind still waiting for a seat."""
    rows = conn.execute(
        """
        SELECT id, platform, source_url, title, creator, discovered_at, viewer_count,
               language, kind, state, job_id, started_at
        FROM discovery_candidates
        WHERE state = 'worthy' AND discovered_at = %s AND kind = %s
        """,
        (discovered_at, kind.value),
    ).fetchall()
    return tuple(_from_row(row) for row in rows)


def latest_discovered_at(conn: Connection) -> datetime | None:
    """The clock of the newest look. Every candidate in that look shares it."""
    row = conn.execute(
        "SELECT max(discovered_at) AS discovered_at FROM discovery_candidates"
    ).fetchone()
    if row is None or row["discovered_at"] is None:
        return None
    discovered = row["discovered_at"]
    if not isinstance(discovered, datetime):
        raise RuntimeError("candidate discovered_at is not a timestamp")
    return discovered


def count_completed_look(conn: Connection, discovered_at: datetime, kind: CandidateKind) -> int:
    """Completed cooks of one kind from one look. A failed cook is not one of them."""
    row = conn.execute(
        """
        SELECT count(*) AS completed
        FROM discovery_candidates AS candidate
        JOIN jobs ON jobs.id = candidate.job_id
        WHERE candidate.discovered_at = %s
          AND candidate.kind = %s
          AND jobs.status = 'COMPLETED'
        """,
        (discovered_at, kind.value),
    ).fetchone()
    if row is None:
        return 0
    return int(row["completed"])


def fetch_candidate(conn: Connection, platform: Platform, url: str) -> Candidate | None:
    row = conn.execute(
        """
        SELECT id, platform, source_url, title, creator, discovered_at, viewer_count,
               language, kind, state, job_id, started_at
        FROM discovery_candidates
        WHERE platform = %s AND source_url = %s
        """,
        (platform.value, url),
    ).fetchone()
    if row is None:
        return None
    return _from_row(row)


def _from_row(row: dict[str, Any]) -> Candidate:
    discovered = row["discovered_at"]
    if not isinstance(discovered, datetime):
        raise RuntimeError("candidate discovered_at is not a timestamp")
    started = row.get("started_at")
    if started is not None and not isinstance(started, datetime):
        raise RuntimeError("candidate started_at is not a timestamp")
    return Candidate(
        id=row["id"],
        platform=Platform(row["platform"]),
        url=row["source_url"],
        title=row["title"],
        creator=row["creator"],
        discovered_at=discovered,
        viewer_count=row["viewer_count"],
        state=CandidateState(row["state"]),
        kind=CandidateKind(row["kind"]),
        job_id=row["job_id"],
        language=row["language"],
        started_at=started,
    )
