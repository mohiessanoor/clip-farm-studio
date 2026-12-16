"""Postgres cost ledger. Stores billed calls without altering jobs."""

import os

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.cost import CostError, CostRow
from domain.job import JobStatus, job_new
from domain.source import url_source
from ledger import ensure_schema, fetch_cost_rows, fetch_job, insert_job, save_cost_rows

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
        connection.execute("TRUNCATE jobs, cost_ledger CASCADE")
        yield connection


def test_ensure_schema_creates_cost_ledger_table(conn: psycopg.Connection) -> None:
    row = conn.execute(
        """
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'cost_ledger'
        """
    ).fetchone()
    assert row is not None
    assert row["table_name"] == "cost_ledger"


def test_save_and_fetch_cost_rows_for_a_fixture_without_a_job(
    conn: psycopg.Connection,
) -> None:
    rows = (
        CostRow(
            provider="workers-ai",
            model="@cf/openai/whisper-large-v3-turbo",
            fixture_id="fixture-alpha",
            billed_units=10.0,
            unit_kind="audio_minute",
            estimated_usd=0.00513,
            wall_seconds=2.4,
            http_status=200,
            succeeded=True,
        ),
        CostRow(
            provider="assemblyai",
            model="universal-2",
            fixture_id="fixture-alpha",
            billed_units=10.0,
            unit_kind="audio_minute",
            estimated_usd=0.025,
            wall_seconds=6.1,
            http_status=429,
            succeeded=False,
        ),
    )
    save_cost_rows(conn, rows)
    assert fetch_cost_rows(conn, fixture_id="fixture-alpha") == rows
    job_count = conn.execute("SELECT count(*) AS n FROM jobs").fetchone()
    assert job_count is not None
    assert int(job_count["n"]) == 0


def test_save_and_fetch_cost_rows_for_a_job_does_not_change_job_state(
    conn: psycopg.Connection,
) -> None:
    job = job_new("job-cost-1", url_source("https://example.com/stream.mp4"))
    insert_job(conn, job)
    rows = (
        CostRow(
            provider="workers-ai",
            model="@cf/openai/whisper-large-v3-turbo",
            job_id=job.id,
            billed_units=5.0,
            unit_kind="audio_minute",
            estimated_usd=0.002565,
            wall_seconds=1.1,
            http_status=200,
            succeeded=True,
        ),
    )
    save_cost_rows(conn, rows)
    assert fetch_cost_rows(conn, job_id=job.id) == rows
    stored_job = fetch_job(conn, job.id)
    assert stored_job is not None
    assert stored_job.status is JobStatus.PENDING
    assert stored_job.clips == ()


def test_unknown_billed_units_and_cost_persist_as_null_not_zero(
    conn: psycopg.Connection,
) -> None:
    row = CostRow(
        provider="gemini",
        model="gemini-2.5-flash",
        fixture_id="fixture-unknown",
        billed_units=None,
        unit_kind=None,
        estimated_usd=None,
        wall_seconds=3.2,
        http_status=200,
        succeeded=True,
    )
    save_cost_rows(conn, (row,))
    fetched = fetch_cost_rows(conn, fixture_id="fixture-unknown")
    assert fetched == (row,)
    assert fetched[0].billed_units is None
    assert fetched[0].estimated_usd is None

    raw = conn.execute(
        """
        SELECT billed_units, unit_kind, estimated_usd
        FROM cost_ledger
        WHERE fixture_id = %s
        """,
        ("fixture-unknown",),
    ).fetchone()
    assert raw is not None
    assert raw["billed_units"] is None
    assert raw["unit_kind"] is None
    assert raw["estimated_usd"] is None


def test_fetch_cost_rows_is_empty_when_none_were_saved(
    conn: psycopg.Connection,
) -> None:
    assert fetch_cost_rows(conn, fixture_id="fixture-missing") == ()
    assert fetch_cost_rows(conn, job_id="job-missing") == ()


def test_fetch_cost_rows_without_a_filter_is_an_error(
    conn: psycopg.Connection,
) -> None:
    with pytest.raises(CostError):
        fetch_cost_rows(conn)


def test_fetch_cost_rows_with_both_filters_returns_only_rows_matching_both(
    conn: psycopg.Connection,
) -> None:
    job = job_new("job-both", url_source("https://example.com/both.mp4"))
    other = job_new("job-other", url_source("https://example.com/other.mp4"))
    insert_job(conn, job)
    insert_job(conn, other)

    def row(fixture_id: str, job_id: str) -> CostRow:
        return CostRow(
            provider="workers-ai",
            model="m",
            fixture_id=fixture_id,
            job_id=job_id,
            billed_units=1.0,
            unit_kind="audio_minute",
            estimated_usd=0.1,
            wall_seconds=1.0,
            http_status=200,
            succeeded=True,
        )

    match = row("fixture-a", job.id)
    save_cost_rows(
        conn,
        (match, row("fixture-a", other.id), row("fixture-b", job.id)),
    )
    assert fetch_cost_rows(conn, fixture_id="fixture-a", job_id=job.id) == (match,)