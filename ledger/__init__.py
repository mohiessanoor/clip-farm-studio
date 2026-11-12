"""The receipt book. One row per job. Survives the process that wrote it."""

from pathlib import Path

import psycopg

from domain.job import CurrentStep, Job, JobStatus
from domain.source import PathSource, UrlSource


def ensure_schema(conn: psycopg.Connection) -> None:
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
    conn.commit()

#conn.execute(sql, parameters) prevents sql injection by using seperate arguments. %s and job_id...

def insert_job(conn: psycopg.Connection, job: Job) -> None:
    if isinstance(job.source, PathSource):
        source_type = "path"
        source_value = str(job.source.path)
    else:
        source_type = "url"
        source_value = job.source.url
    step = None if job.current_step is None else job.current_step.value
    output = None if job.output_path is None else str(job.output_path)
    conn.execute(
        """
        INSERT INTO jobs (
            id, source_type, source_value, status, current_step, output_path, error
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (job.id, source_type, source_value, job.status.value, step, output, job.error),
    )
    conn.commit()


def count_waiting(conn: psycopg.Connection) -> int:
    """How many jobs are PENDING. A cooking or finished job is not waiting."""
    row = conn.execute(
        "SELECT count(*) AS waiting FROM jobs WHERE status = %s",
        (JobStatus.PENDING.value,),
    ).fetchone()
    return int(row["waiting"])


def save_job(conn: psycopg.Connection, job: Job) -> None:
    """Write the worker's transition. The source columns stay as inserted."""
    step = None if job.current_step is None else job.current_step.value
    output = None if job.output_path is None else str(job.output_path)
    updated = conn.execute(
        """
        UPDATE jobs
        SET status = %s, current_step = %s, output_path = %s, error = %s
        WHERE id = %s
        """,
        (job.status.value, step, output, job.error, job.id),
    )
    conn.commit()
    if updated.rowcount != 1:
        raise RuntimeError(f"job {job.id} is not in the ledger")


def fetch_job(conn: psycopg.Connection, job_id: str) -> Job | None:
    row = conn.execute(
        """
        SELECT id, source_type, source_value, status, current_step, output_path, error
        FROM jobs
        WHERE id = %s
        """,
        (job_id,),
    ).fetchone()
    if row is None:
        return None
    return _job_from_row(row)


def _job_from_row(row: dict) -> Job:
    if row["source_type"] == "path":
        source: PathSource | UrlSource = PathSource(path=Path(row["source_value"]))
    else:
        source = UrlSource(url=row["source_value"])
    step = row["current_step"]
    output = row["output_path"]
    ##ensure domain model is used and not the database row. in interest of shared language and trust via post init for wider program.
    ##everyone uses job.status, job.current_step etc and not something else with each their own type ie json tuples etc.
    return Job(
        id=row["id"],
        source=source,
        status=JobStatus(row["status"]),
        current_step=None if step is None else CurrentStep(step),
        output_path=None if output is None else Path(output),
        error=row["error"],
    )
