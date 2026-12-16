import json
import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue
from rq.job import JobStatus

from door.main import create_app
from ledger import ensure_schema
from rail import SERIALIZER

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline_test",
)
ADMIN_DATABASE_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline",
)
REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379/1")
QUEUE_NAME = "studio"

#create a new row for every test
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


@pytest.fixture
def rail(tmp_path: Path):
    """A till aimed at the test book and the studio queue. The queue starts empty."""
    queue = Queue(QUEUE_NAME, connection=Redis.from_url(REDIS_URL), serializer=SERIALIZER)
    queue.empty()
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("TRUNCATE jobs CASCADE")
    with TestClient(create_app(tmp_path, DATABASE_URL, redis_url=REDIS_URL)) as client:
        yield client, queue
    queue.empty()


def _job_count() -> int:
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute("SELECT count(*) FROM jobs").fetchone()
        return int(row[0])


def test_valid_post_enqueues_the_job_id(rail) -> None:
    client, queue = rail
    created = client.post("/jobs", json={"sourceType": "path", "path": "clip.mp4"})
    assert created.status_code == 200
    job_id = created.json()["id"]

    snapshot = client.get(f"/jobs/{job_id}")
    assert snapshot.status_code == 200
    assert snapshot.json()["status"] == "PENDING"
    assert snapshot.json()["current_step"] is None
    assert snapshot.json()["clips"] == []

    tickets = queue.jobs
    assert len(tickets) == 1
    assert tickets[0].args == [job_id]
    assert json.loads(tickets[0].data)[0] == "rail.worker.run"
    assert tickets[0].get_status() is JobStatus.QUEUED
    assert _job_count() == 1


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"sourceType": "url", "url": "file:///C:/secret.mp4"}, 400),
        ({}, 422),
    ],
)
def test_rejected_body_enqueues_nothing(rail, payload: dict, status: int) -> None:
    client, queue = rail
    response = client.post("/jobs", json=payload)
    assert response.status_code == status
    assert len(queue) == 0
    assert _job_count() == 0


def test_rejected_body_does_not_enqueue_another_ticket(rail) -> None:
    client, queue = rail
    created = client.post(
        "/jobs", json={"sourceType": "url", "url": "https://example.com/a.mp4"}
    )
    assert created.status_code == 200
    kept = created.json()["id"]

    rejected = client.post(
        "/jobs", json={"sourceType": "url", "url": "file:///C:/secret.mp4"}
    )
    assert rejected.status_code == 400

    tickets = queue.jobs
    assert len(tickets) == 1
    assert tickets[0].args == [kept]
    assert _job_count() == 1


def test_redis_failure_leaves_no_pending_job(rail, monkeypatch: pytest.MonkeyPatch) -> None:
    from redis.exceptions import RedisError

    client, _queue = rail

    def broken_enqueue(*_args: object, **_kwargs: object) -> object:
        raise RedisError("redis down")

    monkeypatch.setattr(client.app.state.queue, "enqueue", broken_enqueue)
    response = client.post("/jobs", json={"sourceType": "url", "url": "https://example.com/a.mp4"})
    assert response.status_code == 503
    assert response.json() == {"detail": "rail unreachable"}
    assert _job_count() == 0


def test_redis_failure_leaves_no_uploading_row(
    rail, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from psycopg.rows import dict_row
    from redis.exceptions import RedisError

    from domain.clip import Clip
    from domain.job import CurrentStep, job_at_step, job_complete, job_new
    from domain.source import url_source
    from ledger import fetch_upload, insert_job, save_job

    client, _queue = rail
    clip_path = tmp_path / "clip_000.mp4"
    clip_path.write_bytes(b"clip")
    job_id = "jobredisupload1"
    job = job_new(job_id, url_source("https://example.com/a.mp4"))
    finished = job_complete(
        job_at_step(job, CurrentStep.RENDER),
        (Clip(start=0, end=60, text="spoken words", path=clip_path),),
    )
    with psycopg.connect(DATABASE_URL) as conn:
        insert_job(conn, job)
        save_job(conn, finished)

    def broken_enqueue(*_args: object, **_kwargs: object) -> object:
        raise RedisError("redis down")

    monkeypatch.setattr(client.app.state.upload_queue, "enqueue", broken_enqueue)
    response = client.post(f"/jobs/{job_id}/clips/0/upload", json={"platform": "youtube"})
    assert response.status_code == 503
    assert response.json() == {"detail": "rail unreachable"}
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        assert fetch_upload(conn, job_id, "0", "youtube") is None
