"""A dead worker cannot mark its own job. The sweep does."""

import json
import os
import time
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from redis import Redis

from domain.clip import Clip
from domain.job import (
    ABANDONED_ERROR,
    CurrentStep,
    JobStatus,
    job_abandoned,
    job_at_step,
    job_complete,
    job_new,
)
from domain.source import url_source
from door.main import create_app
from ledger import ensure_schema, fetch_job, insert_job, save_abandoned_job, save_job
from rail import job_events_channel
from rail.sweep import sweep_stale_jobs

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline_test",
)
ADMIN_DATABASE_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline",
)
REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379/1")
STALE_AFTER = 2 * 60 * 60


@pytest.fixture(scope="session", autouse=True)
def pipeline_test_database() -> None:
    with psycopg.connect(ADMIN_DATABASE_URL, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = 'pipeline_test'"
        ).fetchone()
        if exists is None:
            conn.execute("CREATE DATABASE pipeline_test")
    with psycopg.connect(DATABASE_URL) as conn:
        ensure_schema(conn)


@pytest.fixture(autouse=True)
def empty_book() -> None:
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("TRUNCATE jobs CASCADE")


def _age(job_id: str, hours: int) -> None:
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(
            "UPDATE jobs SET updated_at = now() - make_interval(hours => %s) WHERE id = %s",
            (hours, job_id),
        )


def _processing(job_id: str, hours_old: int):
    job = job_new(job_id, url_source(f"https://example.com/{job_id}.mp4"))
    working = job_at_step(job, CurrentStep.ALIGN)
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        insert_job(conn, job)
        save_job(conn, working)
    _age(job_id, hours_old)
    return working


def _status(job_id: str) -> tuple[JobStatus, str | None]:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        job = fetch_job(conn, job_id)
    assert job is not None
    return job.status, job.error


def test_a_stale_processing_job_is_marked_failed() -> None:
    _processing("stale-job", hours_old=3)
    failed = sweep_stale_jobs(DATABASE_URL, STALE_AFTER)
    assert [job.id for job in failed] == ["stale-job"]
    assert _status("stale-job") == (JobStatus.FAILED, ABANDONED_ERROR)


def test_a_recent_processing_job_is_left_alone() -> None:
    _processing("busy-job", hours_old=0)
    assert sweep_stale_jobs(DATABASE_URL, STALE_AFTER) == ()
    assert _status("busy-job") == (JobStatus.PROCESSING, None)


def test_only_processing_jobs_are_swept() -> None:
    pending = job_new("old-pending", url_source("https://example.com/p.mp4"))
    done = job_new("old-done", url_source("https://example.com/d.mp4"))
    clip = Clip(start=0, end=60, text="spoken", path=Path("clip_000.mp4"))
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        insert_job(conn, pending)
        insert_job(conn, done)
        save_job(conn, job_complete(job_at_step(done, CurrentStep.RENDER), (clip,)))
    _age("old-pending", 5)
    _age("old-done", 5)
    assert sweep_stale_jobs(DATABASE_URL, STALE_AFTER) == ()
    assert _status("old-pending")[0] is JobStatus.PENDING
    assert _status("old-done")[0] is JobStatus.COMPLETED


def test_a_job_the_worker_finished_keeps_the_workers_answer() -> None:
    working = _processing("race-job", hours_old=3)
    clip = Clip(start=0, end=60, text="spoken", path=Path("clip_000.mp4"))
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        # The sweeper has read the stale row. Then the worker finishes.
        abandoned = job_abandoned(working)
        save_job(conn, job_complete(working, (clip,)))
        assert save_abandoned_job(conn, abandoned, STALE_AFTER) is False
    assert _status("race-job")[0] is JobStatus.COMPLETED


def test_the_sweep_announces_the_failure() -> None:
    _processing("shout-job", hours_old=3)
    listener = Redis.from_url(REDIS_URL)
    pubsub = listener.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(job_events_channel("shout-job"))
    try:
        pubsub.get_message(timeout=1)
        sweep_stale_jobs(DATABASE_URL, STALE_AFTER, REDIS_URL)
        message = None
        deadline = time.monotonic() + 5
        while message is None and time.monotonic() < deadline:
            message = pubsub.get_message(timeout=0.2)
        assert message is not None
        payload = json.loads(message["data"])
        assert payload["status"] == "FAILED"
        assert payload["error"] == ABANDONED_ERROR
    finally:
        pubsub.close()
        listener.close()


def test_the_till_sweeps_in_the_background(tmp_path: Path) -> None:
    _processing("background-job", hours_old=3)
    with TestClient(
        create_app(tmp_path, DATABASE_URL, sweep_interval_seconds=0.05)
    ) as client:
        deadline = time.monotonic() + 5
        status = None
        while time.monotonic() < deadline:
            status = client.get("/jobs/background-job").json()["status"]
            if status == "FAILED":
                break
            time.sleep(0.05)
    assert status == "FAILED"
    assert _status("background-job") == (JobStatus.FAILED, ABANDONED_ERROR)


def test_the_till_does_not_sweep_unless_asked(tmp_path: Path) -> None:
    _processing("quiet-job", hours_old=3)
    with TestClient(create_app(tmp_path, DATABASE_URL)) as client:
        time.sleep(0.3)
        assert client.get("/jobs/quiet-job").json()["status"] == "PROCESSING"


def test_a_book_made_before_the_clock_gets_the_column() -> None:
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("ALTER TABLE jobs DROP COLUMN updated_at")
    with psycopg.connect(DATABASE_URL) as conn:
        ensure_schema(conn)
        row = conn.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_name = 'jobs' AND column_name = 'updated_at'
            """
        ).fetchone()
    assert row is not None
