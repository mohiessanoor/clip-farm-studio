"""CR-005 red tests: bare WATCH uses one board SSE (GET /watch/events?ids=...).

Bindings:
- FR-OPENCLAW-WATCH-BOARD-01: bare watch/follow returns one board fragment with
  exactly one sse-connect to /watch/events?ids=... in paint order, with each
  open job painted using watch_stream_html.
- FR-OPENCLAW-WATCH-BOARD-02: board SSE sends tagged watch_stream_html for one
  job on event name `message`; index.html demuxes by job id.
- INV-OPENCLAW-WATCH-BOARD-01: one browser SSE connection and one Redis pub/sub
  waiter for the board (7 open jobs -> 1 board sse-connect, never 7 per-job).
- INV-OPENCLAW-WATCH-SINGLE-01: watch job <id> / follow <id> keeps per-job
  sse-connect="/jobs/<id>/events" and does not point at /watch/events.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from redis import Redis

from domain.clip import Clip
from domain.job import CurrentStep, job_at_step, job_complete, job_fail, job_new, job_snapshot
from domain.source import url_source
from door.main import create_app
from ledger import ensure_schema, insert_job, save_job
from rail import job_events_channel
from ui.openclaw import watch_stream_html

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline_test",
)
ADMIN_DATABASE_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline",
)
REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:6379/1")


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
def board_client(tmp_path: Path):
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        conn.execute("TRUNCATE jobs CASCADE")
        conn.commit()
    app = create_app(tmp_path, DATABASE_URL, redis_url=REDIS_URL)
    with TestClient(app) as client:
        yield client


def _events(text: str) -> list[tuple[str, str]]:
    """Parse SSE blocks as (event name, joined data HTML)."""
    found: list[tuple[str, str]] = []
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


def _assert_tagged_card(html_payload: str, job_id: str) -> None:
    """Card HTML must carry an attribute tagging the job id for page demux."""
    pattern = re.compile(
        rf'\b(?:data-[a-z0-9_-]*|id)\s*=\s*"[^"]*{re.escape(job_id)}[^"]*"',
        flags=re.IGNORECASE,
    )
    assert pattern.search(html_payload) is not None, (
        f"expected card HTML to tag job id {job_id!r} in an attribute: {html_payload!r}"
    )


# ---------------------------------------------------------------------------
# FR-OPENCLAW-WATCH-BOARD-01 & INV-OPENCLAW-WATCH-BOARD-01 (board HTML)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["watch", "follow"])
def test_bare_watch_two_open_jobs_uses_single_board_sse(
    board_client: TestClient, command: str
) -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        cooking = job_new("job-board-a", url_source("https://example.com/a.mp4"))
        insert_job(conn, cooking)
        save_job(conn, job_at_step(cooking, CurrentStep.ALIGN))
        waiting = job_new("job-board-b", url_source("https://example.com/b.mp4"))
        insert_job(conn, waiting)
        conn.commit()

    response = board_client.post("/search", data={"q": command})
    assert response.status_code == 200
    body = response.text

    assert body.count("sse-connect=") == 1
    assert body.count('hx-ext="sse"') == 1
    match = re.search(r'sse-connect="([^"]+)"', body)
    assert match is not None
    parsed = urlsplit(match.group(1))
    assert parsed.path == "/watch/events"
    assert parse_qs(parsed.query).get("ids") == ["job-board-a,job-board-b"]

    assert "/jobs/job-board-a/events" not in body
    assert "/jobs/job-board-b/events" not in body
    assert watch_stream_html("job-board-a", status="PROCESSING", current_step="align") in body
    assert watch_stream_html("job-board-b", status="PENDING", current_step=None) in body
    _assert_tagged_card(body, "job-board-a")
    _assert_tagged_card(body, "job-board-b")


def test_bare_watch_seven_open_jobs_holds_only_one_board_sse(
    board_client: TestClient,
) -> None:
    """INV-OPENCLAW-WATCH-BOARD-01: seven open jobs must not open seven streams."""
    ids = [f"job-seven-{i}" for i in range(7)]
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        for idx, job_id in enumerate(ids):
            job = job_new(job_id, url_source(f"https://example.com/{job_id}.mp4"))
            insert_job(conn, job)
            if idx == 0:
                save_job(conn, job_at_step(job, CurrentStep.SCRIPT))
        conn.commit()

    response = board_client.post("/search", data={"q": "watch"})
    assert response.status_code == 200
    body = response.text

    assert body.count("sse-connect=") == 1
    assert body.count('hx-ext="sse"') == 1
    match = re.search(r'sse-connect="([^"]+)"', body)
    assert match is not None
    parsed = urlsplit(match.group(1))
    assert parsed.path == "/watch/events"
    raw_ids = parse_qs(parsed.query).get("ids", [""])[0]
    query_ids = [item for item in raw_ids.split(",") if item]
    assert set(query_ids) == set(ids)
    assert len(query_ids) == 7

    # Paint order in HTML matches the order in ?ids=...
    positions = [body.index(f"Job {jid}") for jid in query_ids]
    assert positions == sorted(positions)
    for jid in ids:
        assert f"/jobs/{jid}/events" not in body


# ---------------------------------------------------------------------------
# FR-OPENCLAW-WATCH-BOARD-02 & INV-OPENCLAW-WATCH-BOARD-01 (board SSE door)
# ---------------------------------------------------------------------------


def test_board_sse_streams_single_card_updates_and_ends_when_all_terminal(
    board_client: TestClient, tmp_path: Path
) -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        job_a = job_new("job-live-a", url_source("https://example.com/live-a.mp4"))
        job_b = job_new("job-live-b", url_source("https://example.com/live-b.mp4"))
        insert_job(conn, job_a)
        insert_job(conn, job_b)
        conn.commit()

    clip_path = tmp_path / "clip_000.mp4"
    clip_path.write_bytes(b"mp4")

    published: dict[str, object] = {}

    def drive_updates() -> None:
        publisher = Redis.from_url(REDIS_URL)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                counts = dict(
                    publisher.pubsub_numsub(
                        job_events_channel("job-live-a"),
                        job_events_channel("job-live-b"),
                    )
                )
                a_subs = counts.get(job_events_channel("job-live-a").encode(), 0)
                b_subs = counts.get(job_events_channel("job-live-b").encode(), 0)
                if a_subs >= 1 and b_subs >= 1:
                    published["subs"] = (a_subs, b_subs)
                    break
                time.sleep(0.05)
            else:
                published["error"] = "board stream did not subscribe to both channels"
                return

            # 1. Status change on job-live-a only.
            probing_a = job_at_step(job_a, CurrentStep.PROBE)
            with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
                save_job(conn, probing_a)
                conn.commit()
            publisher.publish(
                job_events_channel("job-live-a"),
                json.dumps(job_snapshot(probing_a)),
            )

            # 2. A job admitted after connect must not join this frozen board.
            late_c = job_new("job-late-c", url_source("https://example.com/late-c.mp4"))
            with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
                insert_job(conn, late_c)
                conn.commit()
            publisher.publish(
                job_events_channel("job-late-c"),
                json.dumps(job_snapshot(late_c)),
            )

            # 3. job-live-a reaches terminal COMPLETED (job-live-b still PENDING).
            done_a = job_complete(
                job_at_step(probing_a, CurrentStep.RENDER),
                (Clip(start=0.0, end=60.0, text="spoken", path=clip_path),),
            )
            with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
                save_job(conn, done_a)
                conn.commit()
            publisher.publish(
                job_events_channel("job-live-a"),
                json.dumps(job_snapshot(done_a)),
            )

            # Brief pause so stream must stay open while job-live-b is non-terminal.
            time.sleep(0.15)

            # 4. job-live-b reaches terminal FAILED -> board stream should end.
            failed_b = job_fail(job_at_step(job_b, CurrentStep.PROBE), "probe failed")
            with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
                save_job(conn, failed_b)
                conn.commit()
            publisher.publish(
                job_events_channel("job-live-b"),
                json.dumps(job_snapshot(failed_b)),
            )
        finally:
            publisher.close()

    driver = threading.Thread(target=drive_updates, daemon=True)
    driver.start()
    with board_client.stream(
        "GET", "/watch/events?ids=job-live-a,job-live-b", timeout=15
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())
    driver.join(timeout=15)

    assert "error" not in published, published.get("error")
    assert published.get("subs") == (1, 1)

    events = _events(text)
    assert events
    assert all(name == "message" for name, _ in events)

    # Every event is a single-job tagged card; late_c never appears (frozen membership).
    for _name, payload in events:
        assert "job-late-c" not in payload

    # Transition on job-live-a yields watch_stream_html for job-live-a only.
    expected_a_probe = watch_stream_html(
        "job-live-a", status="PROCESSING", current_step="probe"
    )
    probe_events = [payload for _n, payload in events if expected_a_probe in payload]
    assert probe_events, f"missing PROCESSING/probe event for job-live-a in {events!r}"
    assert "job-live-b" not in probe_events[0]
    _assert_tagged_card(probe_events[0], "job-live-a")

    # Terminal cards for both jobs were emitted before the stream closed.
    expected_a_done = watch_stream_html(
        "job-live-a", status="COMPLETED", current_step="render"
    )
    expected_b_fail = watch_stream_html(
        "job-live-b", status="FAILED", current_step="probe", error="probe failed"
    )
    assert any(expected_a_done in payload for _n, payload in events)
    assert any(expected_b_fail in payload for _n, payload in events)


def test_board_sse_ends_immediately_when_all_listed_jobs_are_terminal(
    board_client: TestClient,
) -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        j1 = job_new("job-term-1", url_source("https://example.com/t1.mp4"))
        j2 = job_new("job-term-2", url_source("https://example.com/t2.mp4"))
        insert_job(conn, j1)
        insert_job(conn, j2)
        save_job(conn, job_fail(job_at_step(j1, CurrentStep.PROBE), "missing file"))
        save_job(conn, job_fail(job_at_step(j2, CurrentStep.ALIGN), "align failed"))
        conn.commit()

    with board_client.stream(
        "GET", "/watch/events?ids=job-term-1,job-term-2", timeout=10
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())

    events = _events(text)
    assert len(events) >= 2
    assert all(name == "message" for name, _ in events)
    expected_1 = watch_stream_html(
        "job-term-1", status="FAILED", current_step="probe", error="missing file"
    )
    expected_2 = watch_stream_html(
        "job-term-2", status="FAILED", current_step="align", error="align failed"
    )
    assert any(expected_1 in payload for _n, payload in events)
    assert any(expected_2 in payload for _n, payload in events)


# ---------------------------------------------------------------------------
# Refusals on the board door (empty ids, unknown id, unsafe id)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("query", ["", "   ", ",,,"])
def test_board_sse_refuses_empty_ids(board_client: TestClient, query: str) -> None:
    response = board_client.get("/watch/events", params={"ids": query})
    assert response.status_code == 400


def test_board_sse_refuses_unknown_id(board_client: TestClient) -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        existing = job_new("job-known-1", url_source("https://example.com/k1.mp4"))
        insert_job(conn, existing)
        conn.commit()

    missing_only = board_client.get("/watch/events", params={"ids": "job-does-not-exist"})
    assert missing_only.status_code in (400, 404)
    # Guard against vacuous pass when /watch/events route does not exist yet.
    assert missing_only.json().get("detail") != "Not Found"

    mixed = board_client.get(
        "/watch/events", params={"ids": "job-known-1,job-does-not-exist"}
    )
    assert mixed.status_code in (400, 404)
    assert mixed.json().get("detail") != "Not Found"


@pytest.mark.parametrize("unsafe", ["../etc", "job/123", "job 123"])
def test_board_sse_refuses_unsafe_id(board_client: TestClient, unsafe: str) -> None:
    response = board_client.get("/watch/events", params={"ids": unsafe})
    assert response.status_code in (400, 404)
    assert response.json().get("detail") != "Not Found"


# ---------------------------------------------------------------------------
# INV-OPENCLAW-WATCH-SINGLE-01: single-job watch stays on /jobs/<id>/events
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["watch job job-single-1", "follow job-single-1"])
def test_single_job_watch_stays_on_per_job_sse_not_board_door(
    board_client: TestClient, command: str
) -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        job = job_new("job-single-1", url_source("https://example.com/s1.mp4"))
        insert_job(conn, job)
        save_job(conn, job_at_step(job, CurrentStep.PROBE))
        conn.commit()

    response = board_client.post("/search", data={"q": command})
    assert response.status_code == 200
    body = response.text
    assert body.count("sse-connect=") == 1
    assert 'sse-connect="/jobs/job-single-1/events"' in body
    assert "/watch/events" not in body


# ---------------------------------------------------------------------------
# FR-OPENCLAW-WATCH-BOARD-02: index.html demux + closeStreams proof
# ---------------------------------------------------------------------------


def test_index_demuxes_board_sse_messages_by_job_id(board_client: TestClient) -> None:
    response = board_client.get("/")
    assert response.status_code == 200
    body = response.text

    # Existing stream-closing contract still holds.
    assert "htmx.createEventSource" in body
    assert "function closeStreams" in body
    assert body.count("closeStreams();") >= 3

    # Demux listener for SSE message events.
    has_sse_listener = any(
        marker in body
        for marker in (
            "htmx:sseBeforeMessage",
            "htmx:sseMessage",
            'addEventListener("message"',
            "addEventListener('message'",
        )
    )
    assert has_sse_listener, (
        "index.html must listen for board SSE message events to demux cards"
    )

    # Card lookup / update by job id.
    has_job_id_lookup = any(
        marker in body
        for marker in (
            "data-job-id",
            "dataset.jobId",
            "watch-card",
            "watch-job",
        )
    )
    assert has_job_id_lookup, (
        "index.html demux must locate and update the target card by its job id"
    )
