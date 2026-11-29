"""The receipt book. One row per job. Survives the process that wrote it."""

import json
from pathlib import Path

import psycopg

from domain.clip import Clip
from domain.job import CurrentStep, Job, JobStatus
from domain.signal import Signal, SignalKind
from domain.source import PathSource, UrlSource
from domain.upload import Platform, Upload, UploadStatus
from workshop.select import Chooser, Decision
from workshop.spans import Span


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
            PRIMARY KEY (job_id, position)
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
    updated = conn.execute(
        """
        UPDATE jobs
        SET status = %s, current_step = %s, error = %s
        WHERE id = %s
        """,
        (job.status.value, step, job.error, job.id),
    )
    if updated.rowcount == 1:
        _replace_clips(conn, job)
    conn.commit()
    if updated.rowcount != 1:
        raise RuntimeError(f"job {job.id} is not in the ledger")


def fetch_job(conn: psycopg.Connection, job_id: str) -> Job | None:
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


def _replace_clips(conn: psycopg.Connection, job: Job) -> None:
    conn.execute("DELETE FROM generated_clips WHERE job_id = %s", (job.id,))
    for position, clip in enumerate(job.clips):
        conn.execute(
            """
            INSERT INTO generated_clips (
                job_id, position, start_seconds, end_seconds, passage, path
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (job.id, position, clip.start, clip.end, clip.text, str(clip.path)),
        )


def _job_from_row(row: dict, clips: tuple[Clip, ...]) -> Job:
    if row["source_type"] == "path":
        source: PathSource | UrlSource = PathSource(path=Path(row["source_value"]))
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


def fetch_upload(conn: psycopg.Connection, job_id: str, clip_id: str, platform: str) -> Upload | None:
    row = conn.execute(
        """
        SELECT job_id, clip_position, platform, status, error, public_url
        FROM uploads
        WHERE job_id = %s AND clip_position = %s AND platform = %s
        """,
        (job_id, int(clip_id), platform),
    ).fetchone()
    if row is None:
        return None
    return Upload(
        job_id=row["job_id"],
        clip_id=str(row["clip_position"]),
        platform=Platform(row["platform"]),
        status=UploadStatus(row["status"]),
        error=row["error"],
        public_url=row["public_url"],
    )


def save_upload(conn: psycopg.Connection, upload: Upload) -> None:
    conn.execute(
        """
        INSERT INTO uploads (job_id, clip_position, platform, status, error, public_url)
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (job_id, clip_position, platform)
        DO UPDATE SET status = EXCLUDED.status, error = EXCLUDED.error, public_url = EXCLUDED.public_url
        """,
        (
            upload.job_id,
            int(upload.clip_id),
            upload.platform.value,
            upload.status.value,
            upload.error,
            upload.public_url,
        ),
    )
    conn.commit()


def save_signals(conn: psycopg.Connection, job_id: str, signals: tuple[Signal, ...]) -> None:
    conn.execute("DELETE FROM signals WHERE job_id = %s", (job_id,))
    for position, signal in enumerate(signals):
        if signal.job_id != job_id:
            raise RuntimeError("signal job id does not match the ledger job id")
        conn.execute(
            """
            INSERT INTO signals (
                job_id, position, kind, start_seconds, end_seconds, score, metadata_json
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                job_id,
                position,
                signal.kind.value,
                signal.start,
                signal.end,
                signal.score,
                json.dumps(signal.metadata),
            ),
        )
    conn.commit()


def fetch_signals(conn: psycopg.Connection, job_id: str) -> tuple[Signal, ...]:
    rows = conn.execute(
        """
        SELECT kind, start_seconds, end_seconds, score, metadata_json
        FROM signals
        WHERE job_id = %s
        ORDER BY position
        """,
        (job_id,),
    ).fetchall()
    return tuple(
        Signal(
            job_id=job_id,
            kind=SignalKind(row["kind"]),
            start=row["start_seconds"],
            end=row["end_seconds"],
            score=row["score"],
            metadata=_metadata(row["metadata_json"]),
        )
        for row in rows
    )


def _metadata(raw: str) -> dict[str, object]:
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise RuntimeError("signal metadata in ledger is not a dict")
    return parsed


def save_decisions(
    conn: psycopg.Connection, job_id: str, decisions: tuple[Decision, ...]
) -> None:
    conn.execute("DELETE FROM decisions WHERE job_id = %s", (job_id,))
    for position, decision in enumerate(decisions):
        conn.execute(
            """
            INSERT INTO decisions (
                job_id, position, start_seconds, end_seconds, passage, score, chooser, cells_json
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                job_id,
                position,
                decision.span.start,
                decision.span.end,
                decision.span.text,
                decision.score,
                decision.chooser.value,
                json.dumps({kind.value: decision.cells[kind] for kind in SignalKind}),
            ),
        )
    conn.commit()


def fetch_decisions(conn: psycopg.Connection, job_id: str) -> tuple[Decision, ...]:
    rows = conn.execute(
        """
        SELECT start_seconds, end_seconds, passage, score, chooser, cells_json
        FROM decisions
        WHERE job_id = %s
        ORDER BY position
        """,
        (job_id,),
    ).fetchall()
    return tuple(
        Decision(
            span=Span(
                start=row["start_seconds"],
                end=row["end_seconds"],
                text=row["passage"],
            ),
            cells=_cells(row["cells_json"]),
            score=row["score"],
            chooser=Chooser(row["chooser"]),
        )
        for row in rows
    )


def _cells(raw: str) -> dict[SignalKind, float]:
    parsed = _metadata(raw)
    return {kind: float(parsed.get(kind.value, 0.0)) for kind in SignalKind}
