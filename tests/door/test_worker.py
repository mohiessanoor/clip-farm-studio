import os
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue

from domain.source import path_source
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
        conn.execute("TRUNCATE jobs")
    with TestClient(create_app(tmp_path, DATABASE_URL, redis_url=REDIS_URL)) as client:
        yield client, queue
    queue.empty()


def test_worker_records_a_missing_file_as_failed(rail, tmp_path: Path) -> None:
    client, queue = rail
    created = client.post("/jobs", json={"sourceType": "path", "path": "missing.mp4"})
    assert created.status_code == 200
    job_id = created.json()["id"]
    assert len(queue) == 1

    pending = client.get(f"/jobs/{job_id}")
    assert pending.status_code == 200
    assert pending.json()["status"] == "PENDING"

    env = os.environ.copy()
    env["DATABASE_URL"] = DATABASE_URL
    env["REDIS_URL"] = REDIS_URL
    worked = subprocess.run(
        [sys.executable, "-m", "rail"],
        cwd=STUDIO_ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert worked.returncode == 0, worked.stderr

    snapshot = client.get(f"/jobs/{job_id}")
    assert snapshot.status_code == 200
    source = path_source(Path("missing.mp4"), tmp_path)
    assert snapshot.json() == {
        "id": job_id,
        "source": {"sourceType": "path", "path": str(source.path)},
        "status": "FAILED",
        "current_step": "probe",
        "output_path": None,
        "error": f"source file is missing: {source.path}",
    }
    assert len(queue) == 0
