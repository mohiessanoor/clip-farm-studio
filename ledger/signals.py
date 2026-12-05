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


def save_signals(conn: Connection, job_id: str, signals: tuple[Signal, ...]) -> None:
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


def fetch_signals(conn: Connection, job_id: str) -> tuple[Signal, ...]:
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

