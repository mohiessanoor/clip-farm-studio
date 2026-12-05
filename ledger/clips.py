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


def replace_clips(conn: Connection, job: Job) -> None:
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

