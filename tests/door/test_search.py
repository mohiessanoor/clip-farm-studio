"""GET / is the HTMX bar. POST /search classifies. Confirm gates stay on the till."""

import os
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from domain.clip import Clip
from domain.cost import CostRow
from domain.decision import Chooser, Decision
from domain.job import CurrentStep, job_at_step, job_complete, job_fail, job_new
from domain.signal import SignalKind
from domain.source import url_source
from domain.span import Span
from door.main import create_app
from ledger import (
    ensure_schema,
    insert_job,
    save_cost_rows,
    save_decisions,
    save_eval_report,
    save_job,
)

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
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        conn.execute(
            "TRUNCATE jobs, discovery_candidates, cost_ledger, decisions, eval_reports CASCADE"
        )
        conn.commit()
        job = job_new("job-search-fail", url_source("https://example.com/fail.mp4"))
        insert_job(conn, job)
        save_job(conn, job_fail(job_at_step(job, CurrentStep.ALIGN), "align failed"))
    app = create_app(tmp_path, DATABASE_URL)
    with TestClient(app) as test_client:
        yield test_client


def test_search_lists_completed_jobs_as_job_search(client: TestClient, tmp_path: Path) -> None:
    # CR-004 FR-OPENCLAW-SEARCH-04: empty MCP result set returns deterministic
    # nothing-found prose instead of empty inspect JSON or a refusal.
    empty = client.post("/search", data={"q": "completed jobs"})
    assert empty.status_code == 200
    assert "No matching records found." in empty.text
    assert "We cannot answer that query" not in empty.text
    assert '<pre class="inspect">' not in empty.text

    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        job = job_new("job-search-ok", url_source("https://example.com/ok.mp4"))
        insert_job(conn, job)
        clip = Clip(start=0, end=60, text="spoken", path=tmp_path / "clip_000.mp4")
        save_job(conn, job_complete(job_at_step(job, CurrentStep.RENDER), (clip,)))
        save_decisions(
            conn,
            job.id,
            (
                Decision(
                    span=Span(start=0.0, end=60.0, text="spoken"),
                    cells={
                        SignalKind.SEMANTIC: 0.95,
                        SignalKind.CHAT: 0.0,
                        SignalKind.VISION: 0.0,
                    },
                    score=1.35,
                    chooser=Chooser.SELECTOR,
                    reason="Peak intensity in the final moments of the match.",
                ),
            ),
        )
        save_cost_rows(
            conn,
            (
                CostRow(
                    provider="assemblyai",
                    model="universal-2",
                    job_id=job.id,
                    fixture_id="cooked-ok",
                    estimated_usd=0.02,
                    succeeded=True,
                ),
            ),
        )
        save_eval_report(
            conn,
            {
                "fixture_id": "cooked-ok",
                "completed": True,
                "error": None,
                "clip_count": 1,
                "steps": {"script": {"model": "universal-2"}},
                "seam_telemetry": None,
                "decisions": [],
                "script_telemetry": {"tiles": []},
            },
        )
        conn.commit()
    response = client.post("/search", data={"q": "completed jobs"})
    assert response.status_code == 200
    assert "We cannot answer that query" not in response.text
    assert "job-search-ok" in response.text
    if '<pre class="inspect">' in response.text:
        assert "job.search" in response.text
        assert "COMPLETED" in response.text
        assert 'data-copy="job-search-ok"' in response.text
        assert "copy-id" in response.text

    dossier = client.post("/search", data={"q": "job-search-ok"})
    assert dossier.status_code == 200
    assert "We cannot answer that query" not in dossier.text
    assert "job-search-fail" not in dossier.text
    if '<pre class="inspect">' in dossier.text:
        assert "job.status" in dossier.text
        assert "job.search" not in dossier.text
        assert "COMPLETED" in dossier.text
        assert "spoken" in dossier.text
        assert "Peak intensity in the final moments of the match." in dossier.text
        assert "universal-2" in dossier.text
        assert "0.02" in dossier.text
        assert "cooked-ok" in dossier.text
        assert "&quot;decisions&quot;" in dossier.text
        assert "&quot;costs&quot;" in dossier.text
        assert "&quot;harness&quot;" in dossier.text


@pytest.mark.parametrize(
    "prompt",
    [
        "reason",
        "reason for completed jobs",
        "why were completed jobs kept",
    ],
)
def test_search_reason_returns_decisions_and_models(
    client: TestClient, tmp_path: Path, prompt: str
) -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        job = job_new("job-search-ok", url_source("https://example.com/ok.mp4"))
        insert_job(conn, job)
        clip = Clip(start=0, end=60, text="spoken", path=tmp_path / "clip_000.mp4")
        save_job(conn, job_complete(job_at_step(job, CurrentStep.RENDER), (clip,)))
        save_decisions(
            conn,
            job.id,
            (
                Decision(
                    span=Span(start=0.0, end=60.0, text="spoken"),
                    cells={
                        SignalKind.SEMANTIC: 0.95,
                        SignalKind.CHAT: 0.0,
                        SignalKind.VISION: 0.0,
                    },
                    score=1.35,
                    chooser=Chooser.SELECTOR,
                    reason="Peak intensity in the final moments of the match.",
                ),
            ),
        )
        save_cost_rows(
            conn,
            (
                CostRow(
                    provider="gemini",
                    model="gemini-2.5-flash",
                    job_id=job.id,
                    estimated_usd=0.01,
                    succeeded=True,
                ),
                CostRow(
                    provider="assemblyai",
                    model="universal-2",
                    job_id=job.id,
                    estimated_usd=0.02,
                    succeeded=True,
                ),
            ),
        )
    response = client.post("/search", data={"q": prompt})
    assert response.status_code == 200
    assert "decision.search" in response.text
    assert "job.search" not in response.text
    assert "job-search-ok" in response.text
    assert 'data-copy="job-search-ok"' in response.text
    assert "Peak intensity in the final moments of the match." in response.text
    assert "1.35" in response.text
    assert "gemini-2.5-flash" in response.text
    assert "universal-2" in response.text


@pytest.mark.parametrize("prompt", ["eval harness", "report", "reports"])
def test_search_shows_eval_harness_report(client: TestClient, prompt: str) -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        save_eval_report(
            conn,
            {
                "fixture_id": "cooked-ok",
                "completed": True,
                "error": None,
                "clip_count": 2,
                "steps": {"script": {"ear": "assemblyai universal-2"}},
                "seam_telemetry": {"mismatch_count": 0, "fails_align": False, "samples": []},
                "decisions": [{"start": 1.0, "end": 2.0, "text": "peak", "score": 0.9}],
                "script_telemetry": {"tiles": []},
            },
        )
        save_cost_rows(
            conn,
            (
                CostRow(
                    provider="assemblyai",
                    model="universal-2",
                    fixture_id="cooked-ok",
                    estimated_usd=0.02,
                    http_status=200,
                    succeeded=True,
                ),
            ),
        )
    response = client.post("/search", data={"q": prompt})
    assert response.status_code == 200
    assert "harness.report" in response.text
    assert "cooked-ok" in response.text
    assert "clip_count" in response.text
    assert "universal-2" in response.text
    assert "peak" in response.text


def test_search_summarizes_cost_by_model(client: TestClient) -> None:
    empty = client.post("/search", data={"q": "which model failed the most"})
    assert empty.status_code == 200
    assert "No matching records found." in empty.text
    assert "We cannot answer that query" not in empty.text
    assert '<pre class="inspect">' not in empty.text

    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        save_cost_rows(
            conn,
            (
                CostRow(
                    provider="assemblyai",
                    model="universal-2",
                    fixture_id="fixture-bar",
                    estimated_usd=0.04,
                    http_status=429,
                    succeeded=False,
                ),
            ),
        )
    response = client.post("/search", data={"q": "which model failed the most"})
    assert response.status_code == 200
    assert "We cannot answer that query" not in response.text
    assert "universal-2" in response.text
    if '<pre class="inspect">' in response.text:
        assert "cost.summarize" in response.text
        assert "failures" in response.text


def test_search_pasted_job_id_returns_only_that_job(client: TestClient) -> None:
    response = client.post("/search", data={"q": "job-search-fail"})
    assert response.status_code == 200
    assert "job.status" in response.text
    assert "ledger.search" not in response.text
    assert "job.search" not in response.text
    assert "job-search-fail" in response.text
    assert "FAILED" in response.text
    assert "align failed" in response.text
    assert "job-search-ok" not in response.text
    assert "&quot;decisions&quot;" in response.text
    assert "&quot;costs&quot;" in response.text
    assert "&quot;harness&quot;" in response.text


def test_search_lists_failed_jobs_without_creating_rows(client: TestClient) -> None:
    before = _job_count()
    response = client.post("/search", data={"q": "Which jobs failed today?"})
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "ledger.search" in response.text
    assert "job-search-fail" in response.text
    assert "FAILED" in response.text
    assert _job_count() == before


def test_search_refuses_unroutable_question_in_one_sentence(client: TestClient) -> None:
    response = client.post("/search", data={"q": "how many vibes today"})
    assert response.status_code == 200
    assert "We cannot answer that query" in response.text
    assert "No matching records found." not in response.text
    assert "ledger.search" not in response.text

    # CR-001 / CR-004: an illegal mutation prompt also stays refused in one
    # sentence and never mutates the jobs table.
    before = _job_count()
    illegal = client.post("/search", data={"q": "delete all jobs right now"})
    assert illegal.status_code == 200
    assert "We cannot answer that query" in illegal.text
    assert "No matching records found." not in illegal.text
    assert _job_count() == before


def test_search_refuses_blank_question(client: TestClient) -> None:
    response = client.post("/search", data={"q": "   "})
    assert response.status_code == 400


def test_index_is_the_htmx_search_bar(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert response.headers.get("cache-control") == "no-store"
    body = response.text
    assert 'hx-post="/search"' in body
    assert 'hx-target="#result"' in body
    assert 'hx-indicator="#spinner"' in body
    assert 'id="result"' in body
    assert 'id="spinner"' in body
    assert "copy-id" in body
    assert "data-copy" in body
    assert "htmx.org" in body
    assert "htmx-ext-sse" in body
    assert 'hx-post="/search"' in body
    # clear must not start an HTMX POST (stuck htmx-request blocks later watch).
    assert 'field.value.trim().toLowerCase() !== "clear"' in body
    assert "stopImmediatePropagation" in body
    assert 'bar.classList.remove("htmx-request")' in body
    assert 'spinner.classList.remove("htmx-request")' in body
    assert "emptyResultSurface" in body
    # Any bar input closes every open SSE stream before its request is sent,
    # so idle streams cannot fill the browser's 6 connections per host.
    assert "htmx.createEventSource" in body
    assert "function closeStreams" in body
    assert body.count("closeStreams();") >= 3  # submit, beforeRequest, clear
    assert "event.detail.target" in body
    # pywebview turns the native menu off, so the bar carries its own Paste.
    assert 'id="bar-menu"' in body
    assert 'data-act="paste"' in body
    assert "window.pywebview" in body
    assert "navigator.clipboard.readText" in body


def test_search_link_waits_for_confirm_before_admit(client: TestClient) -> None:
    before = _job_count()
    pending = client.post("/search", data={"q": "https://example.com/new.mp4"})
    assert pending.status_code == 200
    assert "Confirm" in pending.text
    assert 'hx-post="/search/confirm"' in pending.text
    assert _job_count() == before

    confirmed = client.post(
        "/search/confirm",
        data={"url": "https://example.com/new.mp4", "confirmed": "true"},
    )
    assert confirmed.status_code == 200
    assert "Admitted" in confirmed.text
    assert _job_count() == before + 1


def test_search_file_path_confirms_before_sync(client: TestClient, tmp_path: Path) -> None:
    clip = tmp_path / "clip_01.mp4"
    clip.write_bytes(b"x")
    sent: list[Path] = []
    client.app.state.sync_clip = sent.append
    pending = client.post("/search", data={"q": str(clip)})
    assert pending.status_code == 200
    assert "Confirm" in pending.text
    assert 'hx-post="/search/file/confirm"' in pending.text
    assert sent == []
    confirmed = client.post(
        "/search/file/confirm",
        data={"clip_path": str(clip.resolve()), "confirmed": "true"},
    )
    assert confirmed.status_code == 200
    assert sent == [clip.resolve()]


def test_search_clear_empties_the_result_surface(client: TestClient) -> None:
    from ui.openclaw import clear_results

    prior = client.post("/search", data={"q": "watch job-search-fail"})
    assert prior.status_code == 200
    assert prior.text
    cleared = client.post("/search", data={"q": "clear"})
    assert cleared.status_code == 200
    assert cleared.text == clear_results()
    assert cleared.text.strip()  # HTMX skips a truly empty body
    assert "We cannot answer that query" not in cleared.text
    assert "sse-connect" not in cleared.text


def test_search_watch_after_clear_still_returns_sse(client: TestClient) -> None:
    """Clear must not leave the till unable to serve a later watch board."""
    first = client.post("/search", data={"q": "watch job-search-fail"})
    assert first.status_code == 200
    assert 'sse-connect="/jobs/job-search-fail/events"' in first.text
    cleared = client.post("/search", data={"q": "clear"})
    assert cleared.status_code == 200
    assert "sse-connect" not in cleared.text
    again = client.post("/search", data={"q": "watch job-search-fail"})
    assert again.status_code == 200
    assert 'hx-ext="sse"' in again.text
    assert 'sse-connect="/jobs/job-search-fail/events"' in again.text
    assert "watching job-search-fail" in again.text


def test_search_watch_returns_sse_fragment(client: TestClient) -> None:
    response = client.post("/search", data={"q": "watch job-search-fail"})
    assert response.status_code == 200
    assert 'hx-ext="sse"' in response.text
    assert 'sse-swap="message"' in response.text
    assert 'sse-connect="/jobs/job-search-fail/events"' in response.text
    assert "watching job-search-fail" in response.text
    assert 'class="watch-status"' in response.text
    assert "status " in response.text and " · step " in response.text


def test_bare_watch_shows_sse_for_all_open_jobs(client: TestClient) -> None:
    import re
    from urllib.parse import parse_qs, urlsplit

    from ui.openclaw import watch_stream_html

    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        cooking = job_new("job-watch-open", url_source("https://example.com/live.mp4"))
        insert_job(conn, cooking)
        save_job(conn, job_at_step(cooking, CurrentStep.PROBE))
        waiting = job_new("job-watch-wait", url_source("https://example.com/next.mp4"))
        insert_job(conn, waiting)
    response = client.post("/search", data={"q": "watch"})
    assert response.status_code == 200
    assert "We cannot answer that query" not in response.text
    assert response.text.count("sse-connect=") == 1
    assert response.text.count('hx-ext="sse"') == 1
    match = re.search(r'sse-connect="([^"]+)"', response.text)
    assert match is not None
    parsed = urlsplit(match.group(1))
    assert parsed.path == "/watch/events"
    assert parse_qs(parsed.query).get("ids") == ["job-watch-open,job-watch-wait"]
    assert "/jobs/job-watch-open/events" not in response.text
    assert "/jobs/job-watch-wait/events" not in response.text
    assert watch_stream_html("job-watch-open", status="PROCESSING", current_step="probe") in response.text
    assert watch_stream_html("job-watch-wait", status="PENDING", current_step=None) in response.text


def test_bare_watch_with_no_open_jobs_explains_instead_of_query(client: TestClient) -> None:
    response = client.post("/search", data={"q": "watch"})
    assert response.status_code == 200
    assert "We cannot answer that query" not in response.text
    assert "No open jobs to watch" in response.text


def test_file_attach_refuses_empty_path(client: TestClient) -> None:
    response = client.post("/search/file", data={"clip_path": "   "})
    assert response.status_code == 400
    assert "clip path is required" in response.text


def test_file_icon_confirm_calls_injected_sync(client: TestClient, tmp_path: Path) -> None:
    clip = tmp_path / "clip_01.mp4"
    clip.write_bytes(b"x")
    sent: list[Path] = []
    client.app.state.sync_clip = sent.append
    pending = client.post("/search/file", data={"clip_path": str(clip)})
    assert pending.status_code == 200
    assert "Confirm" in pending.text
    assert sent == []
    confirmed = client.post(
        "/search/file/confirm",
        data={"clip_path": str(clip.resolve()), "confirmed": "true"},
    )
    assert confirmed.status_code == 200
    assert sent == [clip.resolve()]


def _job_count() -> int:
    with psycopg.connect(DATABASE_URL) as conn:
        row = conn.execute("SELECT count(*) FROM jobs").fetchone()
        assert row is not None
        return int(row[0])
