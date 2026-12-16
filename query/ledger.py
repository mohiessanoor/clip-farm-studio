"""Ledger search read model. Structured records only."""

from typing import Any

import psycopg

from domain.decision import Decision
from domain.job import job_snapshot
from domain.signal import SignalKind
from ledger.inspect import fetch_jobs_matching, search_decisions
from query.jobs import search_jobs
from query.uploads import upload_history

Connection = psycopg.Connection[Any]


def search_ledger(
    conn: Connection,
    *,
    needle: str,
    kind: str = "jobs",
    status: str | None = None,
    job_id: str | None = None,
) -> tuple[dict[str, object], ...]:
    named = (kind or "jobs").strip().lower()
    if named == "jobs":
        return search_jobs(conn, needle=needle, status=status)
    if named == "uploads":
        return upload_history(conn, needle=needle)
    if named == "decisions":
        return tuple(
            _decision_record(found_job_id, decision)
            for found_job_id, decision in search_decisions(
                conn, needle=needle, job_id=job_id
            )
        )
    if named == "clips":
        return _clip_history(conn, needle)
    raise ValueError(f"unknown ledger search kind: {named}")


def _clip_history(conn: Connection, needle: str) -> tuple[dict[str, object], ...]:
    token = (needle or "").strip().lower()
    records: list[dict[str, object]] = []
    for job in fetch_jobs_matching(conn):
        view = job_snapshot(job)
        for clip in view["clips"]:
            if not isinstance(clip, dict):
                continue
            haystack = " ".join(
                [job.id, str(clip.get("path") or ""), str(clip.get("text") or "")]
            ).lower()
            if token and token not in haystack:
                continue
            records.append(
                {
                    "job_id": job.id,
                    "path": clip.get("path"),
                    "start": clip.get("start"),
                    "end": clip.get("end"),
                    "text": clip.get("text"),
                }
            )
    return tuple(records)


def _decision_record(job_id: str, decision: Decision) -> dict[str, object]:
    cells = {kind.value: float(decision.cells.get(kind, 0.0)) for kind in SignalKind}
    return {
        "job_id": job_id,
        "start": decision.span.start,
        "end": decision.span.end,
        "text": decision.span.text,
        "score": decision.score,
        "chooser": decision.chooser.value,
        "reason": decision.reason,
        "cells": cells,
    }
