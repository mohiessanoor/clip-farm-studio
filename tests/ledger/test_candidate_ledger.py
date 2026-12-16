"""Saving a candidate does not open a job."""

import os
from datetime import datetime, timezone

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.candidate import Candidate, CandidateKind, CandidateState, Platform
from ledger import ensure_schema, fetch_candidate, save_candidate

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline_test",
)
ADMIN_DATABASE_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline",
)
_NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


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
        connection.execute("TRUNCATE jobs CASCADE")
        yield connection


def _candidate(url: str = "https://www.twitch.tv/tyrone") -> Candidate:
    return Candidate(
        id="cand-tyrone",
        platform=Platform.TWITCH,
        url=url,
        title="ranked",
        creator="Tyrone",
        discovered_at=_NOW,
        viewer_count=80,
        language="en",
        state=CandidateState.FOUND,
        kind=CandidateKind.LIVE,
    )


def _job_count(connection: psycopg.Connection) -> int:
    row = connection.execute("SELECT count(*) AS n FROM jobs").fetchone()
    assert row is not None
    return int(row["n"])


def test_a_saved_candidate_creates_no_job(conn: psycopg.Connection) -> None:
    stored = save_candidate(conn, _candidate())
    assert stored.url == "https://www.twitch.tv/tyrone"
    assert stored.state is CandidateState.FOUND
    assert stored.language == "en"
    assert _job_count(conn) == 0


def test_the_same_url_is_stored_once(conn: psycopg.Connection) -> None:
    first = save_candidate(conn, _candidate())
    again = _candidate()
    second = save_candidate(
        conn,
        Candidate(
            id="other-id",
            platform=again.platform,
            url=again.url,
            title="a different title",
            creator=again.creator,
            discovered_at=again.discovered_at,
            viewer_count=1,
            state=CandidateState.FOUND,
            kind=CandidateKind.LIVE,
        ),
    )
    assert second.id == first.id
    assert second.title == "a different title"
    assert second.viewer_count == 1
    assert second.state is CandidateState.FOUND
    assert fetch_candidate(conn, Platform.TWITCH, first.url) == second


def test_a_passed_live_channel_reopens_on_a_later_look(conn: psycopg.Connection) -> None:
    from ledger import mark_candidate

    first = save_candidate(conn, _candidate())
    mark_candidate(
        conn,
        Candidate(
            id=first.id,
            platform=first.platform,
            url=first.url,
            title=first.title,
            creator=first.creator,
            discovered_at=first.discovered_at,
            viewer_count=10,
            language=first.language,
            state=CandidateState.PASSED,
            kind=first.kind,
        ),
    )
    later = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    reopened = save_candidate(
        conn,
        Candidate(
            id="new-look-id",
            platform=Platform.TWITCH,
            url=first.url,
            title="tonight's stream",
            creator="Tyrone",
            discovered_at=later,
            viewer_count=200,
            language="en",
            state=CandidateState.FOUND,
            kind=CandidateKind.LIVE,
        ),
        reopen_admitted_before=datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
    )
    assert reopened.id == first.id
    assert reopened.state is CandidateState.FOUND
    assert reopened.title == "tonight's stream"
    assert reopened.viewer_count == 200
    assert reopened.discovered_at == later


def test_an_admitted_url_inside_the_horizon_stays_locked(conn: psycopg.Connection) -> None:
    from ledger import insert_job, mark_candidate
    from domain.job import job_new
    from domain.source import url_source

    first = save_candidate(conn, _candidate())
    job = job_new("job-tyrone", url_source(first.url))
    insert_job(conn, job)
    mark_candidate(
        conn,
        Candidate(
            id=first.id,
            platform=first.platform,
            url=first.url,
            title=first.title,
            creator=first.creator,
            discovered_at=first.discovered_at,
            viewer_count=first.viewer_count,
            language=first.language,
            state=CandidateState.ADMITTED,
            kind=first.kind,
            job_id=job.id,
        ),
    )
    floor = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    again = save_candidate(
        conn,
        Candidate(
            id="other",
            platform=Platform.TWITCH,
            url=first.url,
            title="retry",
            creator="Tyrone",
            discovered_at=datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc),
            viewer_count=500,
            language="en",
            state=CandidateState.FOUND,
            kind=CandidateKind.LIVE,
        ),
        reopen_admitted_before=floor,
    )
    assert again.state is CandidateState.ADMITTED
    assert again.title == "ranked"
    assert again.job_id == job.id
