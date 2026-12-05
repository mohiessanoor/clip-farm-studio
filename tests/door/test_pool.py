"""The till lends a connection per request and takes it back. It never grows past its cap."""

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from door.api import POOL_MAX_SIZE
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


def test_many_requests_return_every_connection_and_stay_under_the_cap(tmp_path: Path) -> None:
    app = create_app(tmp_path, DATABASE_URL)
    with TestClient(app) as client:

        def look(_index: int) -> int:
            return client.get("/jobs/missing").status_code

        with ThreadPoolExecutor(max_workers=30) as threads:
            statuses = list(threads.map(look, range(120)))
        stats = app.state.pool.get_stats()
    assert set(statuses) == {404}
    assert stats["pool_max"] == POOL_MAX_SIZE
    assert stats["pool_size"] <= POOL_MAX_SIZE
    # Every borrowed connection came back.
    assert stats["pool_available"] == stats["pool_size"]


def test_a_request_that_raises_inside_the_block_gives_the_connection_back(
    tmp_path: Path,
) -> None:
    app = create_app(tmp_path, DATABASE_URL)
    with TestClient(app) as client:
        # The 404 is raised while the upload route holds a pooled connection.
        for _ in range(POOL_MAX_SIZE * 2):
            missing = client.post(
                "/jobs/missing/clips/0/upload", json={"platform": "youtube"}
            )
            assert missing.status_code == 404
        stats = app.state.pool.get_stats()
    assert stats["pool_available"] == stats["pool_size"]
