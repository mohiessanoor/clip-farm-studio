"""The till records an upload. It does not open a browser."""

import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from domain.clip import Clip
from domain.job import CurrentStep, job_at_step, job_complete, job_new
from domain.source import url_source
from door.main import create_app
from ledger import ensure_schema, insert_job, save_job

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline_test",
)
ADMIN_DATABASE_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline",
)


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
def client(tmp_path: Path):
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("TRUNCATE jobs CASCADE")
    with TestClient(create_app(tmp_path, DATABASE_URL)) as test_client:
        yield test_client


def _completed_job(clip_path: Path) -> str:
    job_id = "jobupload1"
    job = job_new(job_id, url_source("https://example.com/a.mp4"))
    clip = Clip(start=0, end=60, text="spoken words", path=clip_path)
    finished = job_complete(job_at_step(job, CurrentStep.RENDER), (clip,))
    with psycopg.connect(DATABASE_URL) as conn:
        insert_job(conn, job)
        save_job(conn, finished)
    return job_id


def test_an_upload_request_does_not_open_a_browser(client: TestClient, tmp_path: Path) -> None:
    clip_path = tmp_path / "clip_000.mp4"
    clip_path.write_bytes(b"clip")
    job_id = _completed_job(clip_path)
    response = client.post(
        f"/jobs/{job_id}/clips/0/upload",
        json={"platform": "youtube"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "platform": "youtube",
        "status": "uploading",
        "error": None,
        "public_url": None,
    }
    job = client.get(f"/jobs/{job_id}")
    assert job.json()["status"] == "COMPLETED"
    assert "playwright" not in __import__("sys").modules


def test_a_second_upload_while_uploading_is_rejected(client: TestClient, tmp_path: Path) -> None:
    clip_path = tmp_path / "clip_000.mp4"
    clip_path.write_bytes(b"clip")
    job_id = _completed_job(clip_path)
    first = client.post(f"/jobs/{job_id}/clips/0/upload", json={"platform": "youtube"})
    assert first.status_code == 200
    second = client.post(f"/jobs/{job_id}/clips/0/upload", json={"platform": "youtube"})
    assert second.status_code == 409


def test_list_uploads_returns_rows_for_the_job(client: TestClient, tmp_path: Path) -> None:
    clip_path = tmp_path / "clip_000.mp4"
    clip_path.write_bytes(b"clip")
    job_id = _completed_job(clip_path)
    empty = client.get(f"/jobs/{job_id}/uploads")
    assert empty.status_code == 200
    assert empty.json() == {"uploads": []}
    posted = client.post(f"/jobs/{job_id}/clips/0/upload", json={"platform": "youtube"})
    assert posted.status_code == 200
    listed = client.get(f"/jobs/{job_id}/uploads")
    assert listed.status_code == 200
    assert listed.json() == {
        "uploads": [
            {
                "platform": "youtube",
                "status": "uploading",
                "error": None,
                "public_url": None,
                "job_id": job_id,
                "clip_id": "0",
            }
        ]
    }
    missing = client.get("/jobs/does-not-exist/uploads")
    assert missing.status_code == 404


def test_an_extra_upload_field_is_rejected(client: TestClient, tmp_path: Path) -> None:
    clip_path = tmp_path / "clip_000.mp4"
    clip_path.write_bytes(b"clip")
    job_id = _completed_job(clip_path)
    response = client.post(
        f"/jobs/{job_id}/clips/0/upload",
        json={"platform": "youtube", "password": "no"},
    )
    assert response.status_code == 422
