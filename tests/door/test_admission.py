import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from redis import Redis
from rq import Queue

from domain.job import CurrentStep, job_at_step, job_fail
from door.main import create_app
from rail.admit import WAITING_LIMIT
from ledger import ensure_schema, fetch_job, save_job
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


def _counts() -> tuple[int, int]:
    with psycopg.connect(DATABASE_URL) as conn:
        waiting = conn.execute(
            "SELECT count(*) FROM jobs WHERE status = 'PENDING'"
        ).fetchone()
        total = conn.execute("SELECT count(*) FROM jobs").fetchone()
        return int(waiting[0]), int(total[0])


def _fill(client: TestClient) -> list[str]:
    ids = []
    for number in range(WAITING_LIMIT):
        created = client.post(
            "/jobs",
            json={"sourceType": "url", "url": f"https://example.com/{number}.mp4"},
        )
        assert created.status_code == 200
        ids.append(created.json()["id"])
    return ids


def test_a_job_past_the_waiting_limit_is_refused(rail) -> None:
    client, queue = rail
    _fill(client)
    assert _counts() == (WAITING_LIMIT, WAITING_LIMIT)
    assert len(queue) == WAITING_LIMIT

    refused = client.post(
        "/jobs", json={"sourceType": "url", "url": "https://example.com/overflow.mp4"}
    )
    assert refused.status_code == 429
    assert refused.json() == {"detail": "too many jobs waiting"}
    assert _counts() == (WAITING_LIMIT, WAITING_LIMIT)
    assert len(queue) == WAITING_LIMIT


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"sourceType": "url", "url": "file:///C:/secret.mp4"}, 400),
        ({}, 422),
    ],
)
def test_a_bad_body_at_the_cap_is_still_rejected(rail, payload: dict, status: int) -> None:
    client, queue = rail
    _fill(client)
    response = client.post("/jobs", json=payload)
    assert response.status_code == status
    assert _counts() == (WAITING_LIMIT, WAITING_LIMIT)
    assert len(queue) == WAITING_LIMIT


def test_a_pasted_link_ignores_the_cap_and_goes_to_the_front(rail) -> None:
    client, queue = rail
    waiting_ids = _fill(client)
    assert _counts() == (WAITING_LIMIT, WAITING_LIMIT)

    pending = client.post("/search", data={"q": "https://example.com/pasted.mp4"})
    assert pending.status_code == 200
    confirmed = client.post(
        "/search/confirm",
        data={"url": "https://example.com/pasted.mp4", "confirmed": "true"},
    )
    assert confirmed.status_code == 200
    assert "Admitted" in confirmed.text

    assert _counts() == (WAITING_LIMIT + 1, WAITING_LIMIT + 1)
    assert len(queue) == WAITING_LIMIT + 1
    first = queue.jobs[0].args[0]  # RQ's own id is not the studio job id
    assert first not in waiting_ids
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        pasted = fetch_job(conn, first)
    assert pasted is not None
    assert pasted.source.url == "https://example.com/pasted.mp4"


def test_a_job_that_left_pending_frees_a_slot(rail) -> None:
    client, queue = rail
    ids = _fill(client)
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        waiting = fetch_job(conn, ids[0])
        assert waiting is not None
        save_job(conn, job_fail(job_at_step(waiting, CurrentStep.PROBE), "stopped"))

    admitted = client.post(
        "/jobs", json={"sourceType": "url", "url": "https://example.com/again.mp4"}
    )
    assert admitted.status_code == 200
    assert admitted.json()["id"]
    assert _counts() == (WAITING_LIMIT, WAITING_LIMIT + 1)
    assert len(queue) == WAITING_LIMIT + 1


def test_concurrent_posts_never_exceed_waiting_limit(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    queue = Queue(QUEUE_NAME, connection=Redis.from_url(REDIS_URL), serializer=SERIALIZER)
    queue.empty()
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("TRUNCATE jobs CASCADE")

    app = create_app(tmp_path, DATABASE_URL, redis_url=REDIS_URL)
    with TestClient(app) as client:
        for number in range(WAITING_LIMIT - 1):
            res = client.post(
                "/jobs",
                json={"sourceType": "url", "url": f"https://example.com/seed-{number}.mp4"},
            )
            assert res.status_code == 200

        def post_one(index: int) -> int:
            resp = TestClient(app).post(
                "/jobs",
                json={"sourceType": "url", "url": f"https://example.com/race-{index}.mp4"},
            )
            return resp.status_code

        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(post_one, range(8)))

    queue.empty()
    assert statuses.count(200) == 1
    assert statuses.count(429) == 7
    assert _counts() == (WAITING_LIMIT, WAITING_LIMIT)
