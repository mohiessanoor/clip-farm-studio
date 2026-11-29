import os

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.job import job_new
from domain.signal import Signal, SignalKind
from domain.source import url_source
from ledger import ensure_schema, fetch_signals, insert_job, save_signals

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


def _seed_job(connection: psycopg.Connection, job_id: str = "job-signal-1") -> str:
    insert_job(connection, job_new(job_id, url_source("https://example.com/source.mp4")))
    return job_id


def test_save_and_fetch_signals_for_a_job(conn: psycopg.Connection) -> None:
    job_id = _seed_job(conn)
    signals = (
        Signal(
            job_id=job_id,
            kind=SignalKind.SEMANTIC,
            start=5.0,
            end=15.0,
            score=0.75,
            metadata={"model": "gemini-3.1-flash-lite"},
        ),
        Signal(
            job_id=job_id,
            kind=SignalKind.CHAT,
            start=12.0,
            end=19.0,
            score=0.31,
            metadata={"messages": 14},
        ),
    )
    save_signals(conn, job_id, signals)
    assert fetch_signals(conn, job_id) == signals


def test_saving_signals_replaces_the_previous_set(conn: psycopg.Connection) -> None:
    job_id = _seed_job(conn)
    save_signals(
        conn,
        job_id,
        (
            Signal(
                job_id=job_id,
                kind=SignalKind.SEMANTIC,
                start=5.0,
                end=15.0,
                score=0.75,
                metadata={},
            ),
            Signal(
                job_id=job_id,
                kind=SignalKind.CHAT,
                start=15.0,
                end=25.0,
                score=0.25,
                metadata={},
            ),
        ),
    )
    replacement = (
        Signal(
            job_id=job_id,
            kind=SignalKind.VISION,
            start=40.0,
            end=45.0,
            score=0.9,
            metadata={"label": "goal"},
        ),
    )
    save_signals(conn, job_id, replacement)
    assert fetch_signals(conn, job_id) == replacement


def test_fetch_signals_is_empty_when_none_were_saved(conn: psycopg.Connection) -> None:
    job_id = _seed_job(conn)
    assert fetch_signals(conn, job_id) == ()
