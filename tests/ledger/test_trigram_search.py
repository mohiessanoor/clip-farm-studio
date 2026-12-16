"""Operator inspect uses pg_trgm ranking. Not embeddings. Not a selector."""

import os
from datetime import datetime, timezone

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.candidate import Candidate, CandidateKind, CandidateState, Platform
from domain.decision import Chooser, Decision
from domain.job import job_new
from domain.signal import SignalKind
from domain.source import url_source
from domain.span import Span
from domain.upload import Platform as UploadPlatform
from domain.upload import Upload, UploadStatus
from ledger import ensure_schema, insert_job, save_candidate, save_decisions, save_upload
from ledger.inspect import fetch_jobs_matching, fetch_uploads_matching, search_candidates, search_decisions
from operator_mcp.tools import call_tool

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
def conn():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as connection:
        connection.execute("TRUNCATE jobs, discovery_candidates, cost_ledger CASCADE")
        yield connection


def test_pg_trgm_is_enabled(conn: psycopg.Connection) -> None:
    row = conn.execute("SELECT extname FROM pg_extension WHERE extname = 'pg_trgm'").fetchone()
    assert row is not None


def test_creator_typo_ranks_the_near_match(conn: psycopg.Connection) -> None:
    save_candidate(
        conn,
        Candidate(
            id="cand-shroud",
            platform=Platform.TWITCH,
            url="https://www.twitch.tv/shroud",
            title="ranked night",
            creator="shroud",
            discovered_at=datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc),
            viewer_count=12,
            language="en",
            state=CandidateState.FOUND,
            kind=CandidateKind.LIVE,
        ),
    )
    save_candidate(
        conn,
        Candidate(
            id="cand-other",
            platform=Platform.TWITCH,
            url="https://www.twitch.tv/other",
            title="chatting",
            creator="xqc",
            discovered_at=datetime(2026, 12, 12, 11, 0, tzinfo=timezone.utc),
            viewer_count=8,
            language="en",
            state=CandidateState.FOUND,
            kind=CandidateKind.LIVE,
        ),
    )
    rows = search_candidates(conn, creator="shorud")
    assert rows[0].id == "cand-shroud"
    via_mcp = call_tool(conn, "candidate.search", {"creator": "shorud"})
    assert via_mcp[0]["id"] == "cand-shroud"


def test_title_needle_finds_world_championships(conn: psycopg.Connection) -> None:
    save_candidate(
        conn,
        Candidate(
            id="cand-wcs",
            platform=Platform.YOUTUBE,
            url="https://www.youtube.com/watch?v=wcs",
            title="IEM world championships finals",
            creator="esl",
            discovered_at=datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc),
            viewer_count=40,
            language="en",
            state=CandidateState.FOUND,
            kind=CandidateKind.VOD,
        ),
    )
    rows = search_candidates(conn, needle="world championships")
    assert rows[0].id == "cand-wcs"


def test_decision_trigram_ranks_closer_passage(conn: psycopg.Connection) -> None:
    job_a = job_new("job-dec-a", url_source("https://example.com/a.mp4"))
    job_b = job_new("job-dec-b", url_source("https://example.com/b.mp4"))
    insert_job(conn, job_a)
    insert_job(conn, job_b)
    cells = {
        SignalKind.SEMANTIC: 0.9,
        SignalKind.CHAT: 0.0,
        SignalKind.VISION: 0.0,
    }
    save_decisions(
        conn,
        job_a.id,
        (
            Decision(
                span=Span(start=0, end=60, text="donation train hits the goal"),
                cells=cells,
                score=0.9,
                chooser=Chooser.SELECTOR,
                reason="chat spike on donation train",
            ),
        ),
    )
    save_decisions(
        conn,
        job_b.id,
        (
            Decision(
                span=Span(start=0, end=60, text="quiet looting"),
                cells=cells,
                score=0.2,
                chooser=Chooser.SELECTOR,
                reason="no speech",
            ),
        ),
    )
    rows = search_decisions(conn, needle="donation train")
    assert rows[0][0] == "job-dec-a"
    via_mcp = call_tool(conn, "decision.search", {"needle": "donation train"})
    assert via_mcp[0]["job_id"] == "job-dec-a"


def test_job_search_matches_source_url_fragment(conn: psycopg.Connection) -> None:
    insert_job(conn, job_new("job-src-1", url_source("https://kick.com/paymoneywubby")))
    insert_job(conn, job_new("job-src-2", url_source("https://www.youtube.com/watch?v=abc")))
    jobs = fetch_jobs_matching(conn, needle="paymoneywubby")
    assert jobs[0].id == "job-src-1"
    via_mcp = call_tool(conn, "job.search", {"needle": "paymoneywubby"})
    assert via_mcp[0]["id"] == "job-src-1"
    assert via_mcp[0]["stream"] == "paymoneywubby"


def test_upload_search_matches_timeout_error(conn: psycopg.Connection) -> None:
    job = job_new("job-up-timeout", url_source("https://example.com/t.mp4"))
    insert_job(conn, job)
    save_upload(
        conn,
        Upload(
            job_id=job.id,
            clip_id="0",
            platform=UploadPlatform.YOUTUBE,
            status=UploadStatus.FAILED,
            error="gateway timeout from youtube",
            public_url=None,
        ),
    )
    rows = fetch_uploads_matching(conn, needle="timeout")
    assert rows[0][0].job_id == "job-up-timeout"
    via_mcp = call_tool(conn, "upload.search", {"needle": "timeout"})
    assert via_mcp[0]["job_id"] == "job-up-timeout"
