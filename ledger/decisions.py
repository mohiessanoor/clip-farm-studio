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


def save_decisions(
    conn: Connection, job_id: str, decisions: tuple[Decision, ...]
) -> None:
    conn.execute("DELETE FROM decisions WHERE job_id = %s", (job_id,))
    for position, decision in enumerate(decisions):
        conn.execute(
            """
            INSERT INTO decisions (
                job_id, position, start_seconds, end_seconds, passage, score, chooser, cells_json, reason
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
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
                decision.reason,
            ),
        )
    conn.commit()


def fetch_decisions(conn: Connection, job_id: str) -> tuple[Decision, ...]:
    rows = conn.execute(
        """
        SELECT start_seconds, end_seconds, passage, score, chooser, cells_json, reason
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
            reason=row["reason"] or "",
        )
        for row in rows
    )


def _cells(raw: str) -> dict[SignalKind, float]:
    from ledger.signals import _metadata

    parsed = _metadata(raw)
    cells: dict[SignalKind, float] = {}
    for kind in SignalKind:
        value = parsed.get(kind.value, 0.0)
        cells[kind] = float(value) if isinstance(value, (int, float)) else 0.0
    return cells

