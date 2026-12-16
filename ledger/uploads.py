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


def fetch_uploads_for_job(conn: Connection, job_id: str) -> tuple[Upload, ...]:
    rows = conn.execute(
        """
        SELECT job_id, clip_position, platform, status, error, public_url
        FROM uploads
        WHERE job_id = %s
        ORDER BY clip_position, platform
        """,
        (job_id,),
    ).fetchall()
    return tuple(
        Upload(
            job_id=row["job_id"],
            clip_id=str(row["clip_position"]),
            platform=Platform(row["platform"]),
            status=UploadStatus(row["status"]),
            error=row["error"],
            public_url=row["public_url"],
        )
        for row in rows
    )


def fetch_upload(conn: Connection, job_id: str, clip_id: str, platform: str) -> Upload | None:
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


def save_upload(conn: Connection, upload: Upload) -> None:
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


def delete_upload(conn: Connection, job_id: str, clip_id: str, platform: str) -> None:
    conn.execute(
        "DELETE FROM uploads WHERE job_id = %s AND clip_position = %s AND platform = %s",
        (job_id, int(clip_id), platform),
    )
    conn.commit()

