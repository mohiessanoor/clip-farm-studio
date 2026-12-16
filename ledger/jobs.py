"""Bound SQL for one table of the book."""

import json
from pathlib import Path
from typing import Any

import psycopg

from domain.clip import Clip
from domain.decision import Chooser, Decision
from domain.job import CurrentStep, Job, JobStatus
from domain.signal import Signal, SignalKind
from domain.source import PathSource, UrlSource
from domain.span import Span
from domain.upload import Platform, Upload, UploadStatus

Connection = psycopg.Connection[Any]
_ADMISSION_LOCK_KEY = 420_001


def ensure_schema(conn: Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY,
            source_type TEXT NOT NULL CHECK (source_type IN ('path', 'url')),
            source_value TEXT NOT NULL,
            status TEXT NOT NULL CHECK (
                status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')
            ),
            current_step TEXT CHECK (
                current_step IS NULL
                OR current_step IN (
                    'probe', 'extract', 'script', 'align', 'captions', 'render'
                )
            ),
            output_path TEXT,
            error TEXT
        )
        """
    )
    # The sweeper reads this clock. A book made before it existed gets the column on next start.
    conn.execute(
        "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS generated_clips (
            job_id TEXT NOT NULL REFERENCES jobs (id),
            position INTEGER NOT NULL,
            start_seconds DOUBLE PRECISION NOT NULL,
            end_seconds DOUBLE PRECISION NOT NULL,
            passage TEXT NOT NULL,
            path TEXT NOT NULL,
            PRIMARY KEY (job_id, position)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS uploads (
            job_id TEXT NOT NULL REFERENCES jobs (id),
            clip_position INTEGER NOT NULL,
            platform TEXT NOT NULL CHECK (platform IN ('youtube', 'instagram', 'tiktok')),
            status TEXT NOT NULL CHECK (status IN ('uploading', 'uploaded', 'failed')),
            error TEXT,
            public_url TEXT,
            PRIMARY KEY (job_id, clip_position, platform)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS signals (
            job_id TEXT NOT NULL REFERENCES jobs (id),
            position INTEGER NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('semantic', 'chat', 'vision')),
            start_seconds DOUBLE PRECISION NOT NULL,
            end_seconds DOUBLE PRECISION NOT NULL,
            score DOUBLE PRECISION NOT NULL,
            metadata_json TEXT NOT NULL,
            PRIMARY KEY (job_id, position)
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS decisions (
            job_id TEXT NOT NULL REFERENCES jobs (id),
            position INTEGER NOT NULL,
            start_seconds DOUBLE PRECISION NOT NULL,
            end_seconds DOUBLE PRECISION NOT NULL,
            passage TEXT NOT NULL,
            score DOUBLE PRECISION NOT NULL,
            chooser TEXT NOT NULL CHECK (chooser IN ('even', 'selector')),
            cells_json TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (job_id, position)
        )
        """
    )
    conn.execute(
        """
        ALTER TABLE decisions
        ADD COLUMN IF NOT EXISTS reason TEXT NOT NULL DEFAULT ''
        """
    )
    from ledger.candidates import ensure_candidates
    from ledger.cost import ensure_cost_ledger
    from ledger.eval_reports import ensure_eval_reports

    ensure_candidates(conn)
    ensure_cost_ledger(conn)
    ensure_eval_reports(conn)
    conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS jobs_id_trgm ON jobs USING gin (id gin_trgm_ops)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS jobs_source_value_trgm ON jobs USING gin (source_value gin_trgm_ops)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS decisions_passage_trgm ON decisions USING gin (passage gin_trgm_ops)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS decisions_reason_trgm ON decisions USING gin (reason gin_trgm_ops)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS candidates_creator_trgm ON discovery_candidates USING gin (creator gin_trgm_ops)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS candidates_title_trgm ON discovery_candidates USING gin (title gin_trgm_ops)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS uploads_error_trgm ON uploads USING gin (error gin_trgm_ops)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS uploads_public_url_trgm ON uploads USING gin (public_url gin_trgm_ops)"
    )
    conn.commit()


def insert_job(conn: Connection, job: Job) -> None:
    if isinstance(job.source, PathSource):
        source_type = "path"
        source_value = str(job.source.path)
    else:
        source_type = "url"
        source_value = job.source.url
    step = None if job.current_step is None else job.current_step.value
    conn.execute(
        """
        INSERT INTO jobs (
            id, source_type, source_value, status, current_step, error
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (job.id, source_type, source_value, job.status.value, step, job.error),
    )
    _replace_clips(conn, job)
    conn.commit()


def count_waiting(conn: Connection) -> int:
    """How many jobs are PENDING. A cooking or finished job is not waiting."""
    row = conn.execute(
        "SELECT count(*) AS waiting FROM jobs WHERE status = %s",
        (JobStatus.PENDING.value,),
    ).fetchone()
    if row is None:
        return 0
    return int(row["waiting"])


def admit_job(conn: Connection, job: Job, limit: int | None) -> bool:
    """Atomically check PENDING count and insert the row if below limit.

    ``limit=None`` is a manual admit by the operator: no cap, always inserted.
    """
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (_ADMISSION_LOCK_KEY,))
    if limit is not None and count_waiting(conn) >= limit:
        conn.rollback()
        return False
    insert_job(conn, job)
    return True


def stale_processing_ids(conn: Connection, stale_after_seconds: float) -> list[str]:
    """PROCESSING rows the worker has not touched for longer than any cook can run."""
    rows = conn.execute(
        """
        SELECT id FROM jobs
        WHERE status = %s AND updated_at < now() - make_interval(secs => %s)
        ORDER BY updated_at
        """,
        (JobStatus.PROCESSING.value, float(stale_after_seconds)),
    ).fetchall()
    return [row["id"] for row in rows]


def save_abandoned_job(conn: Connection, job: Job, stale_after_seconds: float) -> bool:
    """Write FAILED only if the row is still PROCESSING and still stale. False means the worker won."""
    step = None if job.current_step is None else job.current_step.value
    updated = conn.execute(
        """
        UPDATE jobs
        SET status = %s, current_step = %s, error = %s, updated_at = now()
        WHERE id = %s AND status = %s AND updated_at < now() - make_interval(secs => %s)
        """,
        (
            job.status.value,
            step,
            job.error,
            job.id,
            JobStatus.PROCESSING.value,
            float(stale_after_seconds),
        ),
    )
    conn.commit()
    return updated.rowcount == 1


def delete_pending_job(conn: Connection, job_id: str) -> None:
    """Remove an unqueued PENDING row when the rail cannot accept its ticket."""
    conn.execute(
        "DELETE FROM jobs WHERE id = %s AND status = %s",
        (job_id, JobStatus.PENDING.value),
    )
    conn.commit()


def save_job(conn: Connection, job: Job) -> None:
    """Write the worker's transition. The source columns stay as inserted."""
    step = None if job.current_step is None else job.current_step.value
    updated = conn.execute(
        """
        UPDATE jobs
        SET status = %s, current_step = %s, error = %s, updated_at = now()
        WHERE id = %s
        """,
        (job.status.value, step, job.error, job.id),
    )
    if updated.rowcount == 1:
        _replace_clips(conn, job)
    conn.commit()
    if updated.rowcount != 1:
        raise RuntimeError(f"job {job.id} is not in the ledger")


def fetch_job(conn: Connection, job_id: str) -> Job | None:
    row = conn.execute(
        """
        SELECT id, source_type, source_value, status, current_step, error
        FROM jobs
        WHERE id = %s
        """,
        (job_id,),
    ).fetchone()
    if row is None:
        return None
    clip_rows = conn.execute(
        """
        SELECT start_seconds, end_seconds, passage, path
        FROM generated_clips
        WHERE job_id = %s
        ORDER BY position
        """,
        (job_id,),
    ).fetchall()
    clips = tuple(
        Clip(
            start=row_clip["start_seconds"],
            end=row_clip["end_seconds"],
            text=row_clip["passage"],
            path=Path(row_clip["path"]),
        )
        for row_clip in clip_rows
    )
    return _job_from_row(row, clips)


def _job_from_row(row: dict[str, Any], clips: tuple[Clip, ...]) -> Job:
    if row["source_type"] == "path":
        stored = Path(row["source_value"])
        path = stored if stored.is_absolute() else stored.resolve()
        source: PathSource | UrlSource = PathSource(path=path)
    else:
        source = UrlSource(url=row["source_value"])
    step = row["current_step"]
    ##ensure domain model is used and not the database row. in interest of shared language and trust via post init for wider program.
    ##everyone uses job.status, job.current_step etc and not something else with each their own type ie json tuples etc.
    return Job(
        id=row["id"],
        source=source,
        status=JobStatus(row["status"]),
        current_step=None if step is None else CurrentStep(step),
        clips=clips,
        error=row["error"],
    )


def _replace_clips(conn: Connection, job: Job) -> None:
    from ledger.clips import replace_clips

    replace_clips(conn, job)
