import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from domain.source import path_source
from door.main import create_app
from ledger import ensure_schema

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline_test",
)
ADMIN_DATABASE_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline",
)


# Connect once per session. CREATE DATABASE cannot run inside a transaction.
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


def _job_count() -> int:
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute("SELECT count(*) FROM jobs").fetchone()
        return int(row[0])


def _assert_rejected(client: TestClient, payload: dict, detail: str) -> None:
    response = client.post("/jobs", json=payload)
    assert response.status_code == 400
    assert response.json() == {"detail": detail}


def test_health(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_path_under_root_is_pending(client: TestClient, tmp_path: Path) -> None:
    created = client.post("/jobs", json={"sourceType": "path", "path": "clip.mp4"})
    assert created.status_code == 200
    body = created.json()
    assert set(body) == {"id"}
    assert body["id"]

    snapshot = client.get(f"/jobs/{body['id']}")
    assert snapshot.status_code == 200
    expected = path_source(Path("clip.mp4"), tmp_path)
    assert snapshot.json() == {
        "id": body["id"],
        "source": {"sourceType": "path", "path": str(expected.path)},
        "status": "PENDING",
        "current_step": None,
        "clips": [],
        "error": None,
    }
    assert _job_count() == 1


def test_https_url_is_pending(client: TestClient) -> None:
    created = client.post(
        "/jobs", json={"sourceType": "url", "url": "https://example.com/a.mp4"}
    )
    assert created.status_code == 200
    job_id = created.json()["id"]
    snapshot = client.get(f"/jobs/{job_id}")
    assert snapshot.status_code == 200
    assert snapshot.json() == {
        "id": job_id,
        "source": {"sourceType": "url", "url": "https://example.com/a.mp4"},
        "status": "PENDING",
        "current_step": None,
        "clips": [],
        "error": None,
    }


def test_path_outside_root_is_rejected(client: TestClient, tmp_path: Path) -> None:
    outside = tmp_path.parent / "secret.mp4"
    _assert_rejected(
        client,
        {"sourceType": "path", "path": str(outside)},
        "path is outside media root",
    )


def test_parent_escape_is_rejected(client: TestClient) -> None:
    _assert_rejected(
        client,
        {"sourceType": "path", "path": str(Path("..") / "secret.mp4")},
        "path is outside media root",
    )


def test_file_url_is_rejected(client: TestClient) -> None:
    _assert_rejected(
        client,
        {"sourceType": "url", "url": "file:///C:/secret.mp4"},
        "url is not http(s)",
    )


@pytest.mark.parametrize("url", ["http://:8080/x", "http://user@/x"])
def test_a_url_without_a_host_is_rejected_and_inserts_no_row(client: TestClient, url: str) -> None:
    _assert_rejected(client, {"sourceType": "url", "url": url}, "url has no host")
    assert _job_count() == 0


def test_blank_url_is_rejected(client: TestClient) -> None:
    _assert_rejected(client, {"sourceType": "url", "url": "   "}, "url is empty")


def test_rejected_source_inserts_no_row(client: TestClient) -> None:
    _assert_rejected(
        client,
        {"sourceType": "url", "url": "file:///C:/secret.mp4"},
        "url is not http(s)",
    )
    assert _job_count() == 0


def test_rejected_source_does_not_replace_a_stored_job(client: TestClient) -> None:
    created = client.post(
        "/jobs", json={"sourceType": "url", "url": "https://example.com/a.mp4"}
    )
    kept = created.json()["id"]
    rejected = client.post(
        "/jobs", json={"sourceType": "url", "url": "file:///C:/secret.mp4"}
    )
    assert rejected.status_code == 400
    assert "id" not in rejected.json()
    snapshot = client.get(f"/jobs/{kept}")
    assert snapshot.status_code == 200
    assert snapshot.json()["status"] == "PENDING"
    assert _job_count() == 1


def test_unknown_job_is_missing(client: TestClient) -> None:
    response = client.get("/jobs/missing")
    assert response.status_code == 404
    assert response.json() == {"detail": "job not found"}


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"sourceType": "path"},
        {"sourceType": "url", "url": "https://example.com/a.mp4", "fail": True},
        {"sourceType": "file", "path": "clip.mp4"},
    ],
)
def test_malformed_body_is_rejected(client: TestClient, payload: dict) -> None:
    response = client.post("/jobs", json=payload)
    assert response.status_code == 422
    assert _job_count() == 0


def test_a_new_process_reads_the_stored_ticket(client: TestClient, tmp_path: Path) -> None:
    created = client.post("/jobs", json={"sourceType": "path", "path": "clip.mp4"})
    assert created.status_code == 200
    body = created.json()
    expected = path_source(Path("clip.mp4"), tmp_path)
    other_root = tmp_path / "other-till"
    other_root.mkdir()
    with TestClient(create_app(other_root, DATABASE_URL)) as other:
        snapshot = other.get(f"/jobs/{body['id']}")
    assert snapshot.status_code == 200
    assert snapshot.json() == {
        "id": body["id"],
        "source": {"sourceType": "path", "path": str(expected.path)},
        "status": "PENDING",
        "current_step": None,
        "clips": [],
        "error": None,
    }
