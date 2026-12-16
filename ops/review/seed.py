"""Seed a review book. The till serves these rows. No worker cooks them."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from domain.clip import Clip
from domain.job import CurrentStep, Job, JobStatus, job_new
from domain.source import url_source
from ledger import ensure_schema, fetch_job, insert_job

PENDING_ID = "review-pending"
COMPLETED_ID = "review-completed"
FAILED_ID = "review-failed"


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("DATABASE_URL is not set")
    return url


def _seed_jobs() -> tuple[Job, Job, Job]:
    pending = job_new(
        PENDING_ID,
        url_source("https://example.invalid/review-pending"),
    )
    completed = Job(
        id=COMPLETED_ID,
        source=url_source("https://example.invalid/review-completed"),
        status=JobStatus.COMPLETED,
        current_step=CurrentStep.RENDER,
        clips=(
            Clip(
                start=0.0,
                end=60.0,
                text="Review clip from a seeded completed job.",
                path=Path("/media/review-completed.mp4"),
            ),
        ),
        error=None,
    )
    failed = Job(
        id=FAILED_ID,
        source=url_source("https://example.invalid/review-failed"),
        status=JobStatus.FAILED,
        current_step=CurrentStep.PROBE,
        clips=(),
        error="No playable streams found on this URL: https://example.invalid/review-failed",
    )
    return pending, completed, failed


def main() -> None:
    with psycopg.connect(_database_url(), row_factory=dict_row) as conn:
        ensure_schema(conn)
        inserted = 0
        for job in _seed_jobs():
            if fetch_job(conn, job.id) is None:
                insert_job(conn, job)
                inserted += 1
        print(f"review seed ready inserted={inserted}", flush=True)
        print(f"watch {PENDING_ID}", flush=True)
        print("show completed jobs", flush=True)
        print("show failed jobs", flush=True)


if __name__ == "__main__":
    main()
