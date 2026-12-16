import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue

from domain.source import path_source
from door.main import create_app
from ledger import ensure_schema
from rail import SERIALIZER, job_events_channel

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
STUDIO_ROOT = Path(__file__).resolve().parents[2]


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
    queue = Queue(QUEUE_NAME, connection=Redis.from_url(REDIS_URL), serializer=SERIALIZER)
    queue.empty()
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("TRUNCATE jobs CASCADE")
    with TestClient(create_app(tmp_path, DATABASE_URL, redis_url=REDIS_URL)) as client:
        yield client, queue
    queue.empty()


def _events(text: str) -> list[tuple[str, str]]:
    """Parse SSE blocks as (event name, joined data HTML)."""
    found = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        name = None
        data_lines: list[str] = []
        for line in block.split("\n"):
            if line.startswith("event:"):
                name = line.removeprefix("event:").strip()
            elif line.startswith("data:"):
                data_lines.append(line.removeprefix("data:").strip())
        if name is not None and data_lines:
            found.append((name, "\n".join(data_lines)))
    return found


def _assert_watch_message(html: str, job_id: str, status: str, step: str | None, error: str | None) -> None:
    assert f"Job {job_id}" in html
    assert f"watching {job_id}" in html
    assert f"status {status}" in html
    if step is None:
        assert "step —" in html
    else:
        assert f"step {step}" in html
    if error:
        assert error in html


def _run_worker() -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = DATABASE_URL
    env["REDIS_URL"] = REDIS_URL
    return subprocess.run(
        [sys.executable, "-m", "rail"],
        cwd=STUDIO_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_unknown_job_events_are_missing(rail) -> None:
    client, _queue = rail
    response = client.get("/jobs/missing/events")
    assert response.status_code == 404
    assert response.json() == {"detail": "job not found"}


def test_listener_hears_the_failure(rail, tmp_path: Path) -> None:
    client, queue = rail
    created = client.post("/jobs", json={"sourceType": "path", "path": "missing.mp4"})
    assert created.status_code == 200
    job_id = created.json()["id"]
    assert len(queue) == 1
    source = path_source(Path("missing.mp4"), tmp_path).path
    worker_box: dict[str, subprocess.CompletedProcess[str]] = {}

    def run_once_listening() -> None:
        watcher = Redis.from_url(REDIS_URL)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                _channel, listeners = watcher.pubsub_numsub(job_events_channel(job_id))[0]
                if listeners >= 1:
                    worker_box["worked"] = _run_worker()
                    return
                time.sleep(0.05)
        finally:
            watcher.close()

    worker = threading.Thread(target=run_once_listening, daemon=True)
    worker.start()
    with client.stream("GET", f"/jobs/{job_id}/events", timeout=20) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())
    worker.join(timeout=30)
    worked = worker_box["worked"]
    assert worked.returncode == 0, worked.stderr
    events = _events(text)
    assert [name for name, _ in events] == ["message", "message", "message"]
    _assert_watch_message(events[0][1], job_id, "PENDING", None, None)
    _assert_watch_message(events[1][1], job_id, "PROCESSING", "probe", None)
    _assert_watch_message(
        events[2][1],
        job_id,
        "FAILED",
        "probe",
        f"source file is missing: {source}",
    )


def test_late_listener_reads_the_failed_row(rail, tmp_path: Path) -> None:
    client, _queue = rail
    created = client.post("/jobs", json={"sourceType": "path", "path": "missing.mp4"})
    job_id = created.json()["id"]
    source = path_source(Path("missing.mp4"), tmp_path).path
    worked = _run_worker()
    assert worked.returncode == 0, worked.stderr

    with client.stream("GET", f"/jobs/{job_id}/events", timeout=10) as response:
        assert response.status_code == 200
        text = "".join(response.iter_text())
    events = _events(text)
    assert [name for name, _ in events] == ["message"]
    _assert_watch_message(
        events[0][1],
        job_id,
        "FAILED",
        "probe",
        f"source file is missing: {source}",
    )
