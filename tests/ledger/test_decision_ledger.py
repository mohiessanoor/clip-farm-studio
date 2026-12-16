import os

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.job import job_new
from domain.signal import SignalKind
from domain.source import url_source
from ledger import ensure_schema, fetch_decisions, insert_job, save_decisions
from domain.decision import Chooser, Decision
from domain.span import Span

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
        connection.execute("TRUNCATE jobs CASCADE")
        yield connection


def _seed_job(connection: psycopg.Connection, job_id: str = "job-decision-1") -> str:
    insert_job(connection, job_new(job_id, url_source("https://example.com/source.mp4")))
    return job_id


def _decision(
    start: float,
    end: float,
    text: str,
    *,
    score: float,
    chooser: Chooser,
    cells: dict[SignalKind, float] | None = None,
    reason: str = "",
) -> Decision:
    return Decision(
        span=Span(start=start, end=end, text=text),
        cells=cells
        or {
            SignalKind.SEMANTIC: 0.0,
            SignalKind.CHAT: 0.0,
            SignalKind.VISION: 0.0,
        },
        score=score,
        chooser=chooser,
        reason=reason,
    )


def test_save_and_fetch_decisions_for_a_job(conn: psycopg.Connection) -> None:
    job_id = _seed_job(conn)
    decisions = (
        _decision(
            60,
            120,
            "later",
            score=1.5,
            chooser=Chooser.SELECTOR,
            cells={
                SignalKind.SEMANTIC: 1.0,
                SignalKind.CHAT: 0.5,
                SignalKind.VISION: 0.0,
            },
            reason="Clear punchline.",
        ),
        _decision(0, 60, "early", score=0.0, chooser=Chooser.SELECTOR),
    )
    save_decisions(conn, job_id, decisions)
    assert fetch_decisions(conn, job_id) == decisions


def test_saving_decisions_replaces_the_previous_set(conn: psycopg.Connection) -> None:
    job_id = _seed_job(conn)
    save_decisions(
        conn,
        job_id,
        (_decision(0, 60, "first", score=0.0, chooser=Chooser.EVEN),),
    )
    replacement = (
        _decision(540, 600, "last", score=1.0, chooser=Chooser.SELECTOR),
    )
    save_decisions(conn, job_id, replacement)
    assert fetch_decisions(conn, job_id) == replacement


def test_fetch_decisions_is_empty_when_none_were_saved(conn: psycopg.Connection) -> None:
    job_id = _seed_job(conn)
    assert fetch_decisions(conn, job_id) == ()
