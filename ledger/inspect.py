"""SELECT-only operator reads. These functions do not write the book."""

from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import psycopg

from domain.candidate import Candidate, CandidateState, Platform
from domain.decision import Chooser, Decision
from domain.job import Job
from domain.signal import SignalKind
from domain.span import Span
from domain.upload import Platform as UploadPlatform
from domain.upload import Upload, UploadStatus
from ledger.candidates import _from_row
from ledger.decisions import _cells
from ledger.jobs import fetch_job
from workshop.tray import label_from_url

Connection = psycopg.Connection[Any]
# Default pg_trgm.similarity_threshold is 0.3. "shorud" vs "shroud" is ~0.27.
SIMILARITY_FLOOR = 0.2


def list_job_ids(
    conn: Connection,
    *,
    status: str | None = None,
    needle: str | None = None,
) -> tuple[str, ...]:
    where, params, order = _job_list_filter(status=status, needle=needle)
    rows = conn.execute(
        f"SELECT id FROM jobs {where} ORDER BY {order}",
        params,
    ).fetchall()
    return tuple(row["id"] for row in rows)


def list_job_listings(
    conn: Connection,
    *,
    status: str | None = None,
    needle: str | None = None,
) -> tuple[dict[str, object], ...]:
    """Job list for inspect. Does not hydrate clips, so one illegal span cannot blank the list."""
    where, params, order = _job_list_filter(status=status, needle=needle)
    rows = conn.execute(
        f"""
        SELECT jobs.id, jobs.source_type, jobs.source_value, jobs.status,
               jobs.current_step, jobs.error, jobs.updated_at,
               seated.creator, seated.title
        FROM jobs
        LEFT JOIN LATERAL (
            SELECT creator, title
            FROM discovery_candidates
            WHERE job_id = jobs.id
            ORDER BY discovered_at DESC
            LIMIT 1
        ) seated ON TRUE
        {where}
        ORDER BY {order}
        """,
        params,
    ).fetchall()
    return tuple(_job_listing(row) for row in rows)


def fetch_jobs_matching(
    conn: Connection,
    *,
    status: str | None = None,
    needle: str | None = None,
) -> tuple[Job, ...]:
    return tuple(
        job
        for job_id in list_job_ids(conn, status=status, needle=needle)
        if (job := fetch_job(conn, job_id)) is not None
    )


def _job_list_filter(
    *,
    status: str | None,
    needle: str | None,
) -> tuple[str, dict[str, object], str]:
    clauses: list[str] = []
    params: dict[str, object] = {}
    query = (needle or "").strip()
    if status is not None:
        clauses.append("jobs.status = %(status)s")
        params["status"] = status
    if query:
        clauses.append(
            "(jobs.id ILIKE %(like)s OR similarity(jobs.id, %(q)s) >= %(floor)s "
            "OR jobs.source_value ILIKE %(like)s "
            "OR similarity(jobs.source_value, %(q)s) >= %(floor)s)"
        )
        params["like"] = f"%{query}%"
        params["q"] = query
        params["floor"] = SIMILARITY_FLOOR
        order = (
            "GREATEST(similarity(jobs.id, %(q)s), similarity(jobs.source_value, %(q)s)) DESC, "
            "jobs.updated_at DESC, jobs.id"
        )
    else:
        order = "jobs.updated_at DESC, jobs.id"
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params, order


def _job_listing(row: dict[str, Any]) -> dict[str, object]:
    if row["source_type"] == "path":
        source: dict[str, object] = {"sourceType": "path", "path": row["source_value"]}
    else:
        source = {"sourceType": "url", "url": row["source_value"]}
    stamp = row["updated_at"]
    if stamp is not None and hasattr(stamp, "isoformat"):
        updated_at: object = stamp.isoformat()
    else:
        updated_at = stamp
    return {
        "id": row["id"],
        "stream": _stream_name(row),
        "source": source,
        "status": row["status"],
        "current_step": row["current_step"],
        "error": row["error"],
        "updated_at": updated_at,
    }


def _stream_name(row: dict[str, Any]) -> str:
    creator = str(row.get("creator") or "").strip()
    if creator:
        return creator
    title = str(row.get("title") or "").strip()
    if title:
        return title
    stored = str(row.get("source_value") or "").strip()
    if row.get("source_type") == "url":
        labeled = label_from_url(stored)
        if labeled:
            return labeled
        parts = [part for part in urlparse(stored).path.split("/") if part]
        if parts:
            return Path(parts[-1]).stem
        return stored
    if stored:
        return Path(stored).stem
    return ""


def fetch_job_updated_at(conn: Connection, job_id: str) -> datetime | None:
    row = conn.execute(
        "SELECT updated_at FROM jobs WHERE id = %s",
        (job_id,),
    ).fetchone()
    if row is None:
        return None
    stamp = row["updated_at"]
    if stamp is not None and not isinstance(stamp, datetime):
        raise RuntimeError("jobs.updated_at is not a timestamp")
    return stamp


def search_decisions(
    conn: Connection,
    *,
    needle: str | None = None,
    job_id: str | None = None,
) -> tuple[tuple[str, Decision], ...]:
    clauses: list[str] = []
    params: dict[str, object] = {}
    query = (needle or "").strip()
    if job_id is not None and job_id.strip():
        clauses.append("job_id = %(job_id)s")
        params["job_id"] = job_id.strip()
    if query:
        clauses.append(
            "(passage ILIKE %(like)s OR similarity(passage, %(q)s) >= %(floor)s "
            "OR reason ILIKE %(like)s OR similarity(reason, %(q)s) >= %(floor)s)"
        )
        params["like"] = f"%{query}%"
        params["q"] = query
        params["floor"] = SIMILARITY_FLOOR
        order = (
            "GREATEST(similarity(passage, %(q)s), similarity(reason, %(q)s)) DESC, "
            "job_id, position"
        )
    else:
        order = "job_id, position"
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT job_id, start_seconds, end_seconds, passage, score, chooser, cells_json, reason
        FROM decisions
        {where}
        ORDER BY {order}
        """,
        params,
    ).fetchall()
    found: list[tuple[str, Decision]] = []
    for row in rows:
        found.append(
            (
                row["job_id"],
                Decision(
                    span=Span(
                        start=row["start_seconds"],
                        end=row["end_seconds"],
                        text=row["passage"],
                    ),
                    cells=_cells(row["cells_json"]),
                    score=row["score"],
                    chooser=Chooser(row["chooser"]),
                    reason=row["reason"] or "",
                ),
            )
        )
    return tuple(found)


def search_candidates(
    conn: Connection,
    *,
    creator: str | None = None,
    candidate_id: str | None = None,
    state: str | None = None,
    needle: str | None = None,
) -> tuple[Candidate, ...]:
    clauses: list[str] = []
    params: dict[str, object] = {}
    if candidate_id is not None and candidate_id.strip():
        clauses.append("id = %(candidate_id)s")
        params["candidate_id"] = candidate_id.strip()
    creator_query = (creator or "").strip()
    if creator_query:
        clauses.append(
            "(creator ILIKE %(creator_like)s OR similarity(creator, %(creator)s) >= %(floor)s)"
        )
        params["creator_like"] = f"%{creator_query}%"
        params["creator"] = creator_query
        params["floor"] = SIMILARITY_FLOOR
    title_query = (needle or "").strip()
    if title_query:
        clauses.append(
            "(title ILIKE %(title_like)s OR similarity(title, %(title)s) >= %(floor)s "
            "OR creator ILIKE %(title_like)s OR similarity(creator, %(title)s) >= %(floor)s)"
        )
        params["title_like"] = f"%{title_query}%"
        params["title"] = title_query
        params["floor"] = SIMILARITY_FLOOR
    if state is not None and state.strip():
        clauses.append("state = %(state)s")
        params["state"] = CandidateState(state.strip()).value
    if not clauses:
        return ()
    if "title" in params:
        order = (
            "GREATEST(similarity(title, %(title)s), similarity(creator, %(title)s)) DESC, "
            "discovered_at DESC, id"
        )
    elif "creator" in params:
        order = "similarity(creator, %(creator)s) DESC, discovered_at DESC, id"
    else:
        order = "discovered_at DESC, id"
    rows = conn.execute(
        f"""
        SELECT id, platform, source_url, title, creator, discovered_at, viewer_count,
               language, kind, state, job_id, started_at
        FROM discovery_candidates
        WHERE {' AND '.join(clauses)}
        ORDER BY {order}
        """,
        params,
    ).fetchall()
    return tuple(_from_row(row) for row in rows)


def fetch_uploads_matching(
    conn: Connection,
    *,
    status: str | None = None,
    since: datetime | None = None,
    needle: str | None = None,
) -> tuple[tuple[Upload, datetime | None], ...]:
    clauses: list[str] = []
    params: dict[str, object] = {}
    if status is not None and status.strip():
        clauses.append("uploads.status = %(status)s")
        params["status"] = UploadStatus(status.strip()).value
    if since is not None:
        clauses.append("jobs.updated_at >= %(since)s")
        params["since"] = since
    query = (needle or "").strip()
    if query:
        clauses.append(
            "(COALESCE(uploads.error, '') ILIKE %(like)s "
            "OR similarity(COALESCE(uploads.error, ''), %(q)s) >= %(floor)s "
            "OR COALESCE(uploads.public_url, '') ILIKE %(like)s "
            "OR similarity(COALESCE(uploads.public_url, ''), %(q)s) >= %(floor)s)"
        )
        params["like"] = f"%{query}%"
        params["q"] = query
        params["floor"] = SIMILARITY_FLOOR
        order = (
            "GREATEST(similarity(COALESCE(uploads.error, ''), %(q)s), "
            "similarity(COALESCE(uploads.public_url, ''), %(q)s)) DESC, "
            "jobs.updated_at DESC, uploads.job_id, uploads.clip_position, uploads.platform"
        )
    else:
        order = "jobs.updated_at DESC, uploads.job_id, uploads.clip_position, uploads.platform"
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    rows = conn.execute(
        f"""
        SELECT
            uploads.job_id,
            uploads.clip_position,
            uploads.platform,
            uploads.status,
            uploads.error,
            uploads.public_url,
            jobs.updated_at
        FROM uploads
        JOIN jobs ON jobs.id = uploads.job_id
        {where}
        ORDER BY {order}
        """,
        params,
    ).fetchall()
    found: list[tuple[Upload, datetime | None]] = []
    for row in rows:
        stamp = row["updated_at"]
        if stamp is not None and not isinstance(stamp, datetime):
            raise RuntimeError("jobs.updated_at is not a timestamp")
        found.append(
            (
                Upload(
                    job_id=row["job_id"],
                    clip_id=str(row["clip_position"]),
                    platform=UploadPlatform(row["platform"]),
                    status=UploadStatus(row["status"]),
                    error=row["error"],
                    public_url=row["public_url"],
                ),
                stamp,
            )
        )
    return tuple(found)
