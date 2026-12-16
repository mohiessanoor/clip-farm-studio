"""Stage 7 M3: ingest decisions.json and full trays without inventing zero-cost rows."""

import os
import shutil
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.job import JobStatus, job_new
from domain.source import url_source
from eval.ingest import ingest_decisions, ingest_tray
from ledger import ensure_schema, fetch_cost_rows, fetch_job, insert_job

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(__file__).resolve().parent / "data"
DECISIONS_FIXTURE = DATA_DIR / "decisions_sample.json"
SEAM_FIXTURE = DATA_DIR / "seam_telemetry_sample.json"
SCRIPT_FIXTURE = DATA_DIR / "script_telemetry_sample.json"

REAL_SLICE_JOB_ID = "2b7089967ffc4ebab0d13ae19c89d886"
REAL_SLICE_TRAY = ROOT / "out" / f"render_vertical_slice_src_{REAL_SLICE_JOB_ID}"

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


def test_ingest_decisions_reads_score_chooser_cells_and_reason() -> None:
    records = ingest_decisions(DECISIONS_FIXTURE)

    assert len(records) == 2

    first, second = records
    assert first.start == pytest.approx(0.1)
    assert first.end == pytest.approx(60.04)
    assert first.score == pytest.approx(1.35)
    assert first.chooser == "selector"
    assert first.cells == {
        "semantic": pytest.approx(0.95),
        "chat": pytest.approx(0.4),
        "vision": pytest.approx(0.0),
    }
    assert first.reason == "Peak intensity in the final moments of the match."

    assert second.start == pytest.approx(120.0)
    assert second.end == pytest.approx(180.0)
    assert second.score == pytest.approx(0.0)
    assert second.chooser == "even"
    assert second.cells == {
        "semantic": pytest.approx(0.0),
        "chat": pytest.approx(0.0),
        "vision": pytest.approx(0.0),
    }
    assert second.reason == ""


def test_ingest_decisions_does_not_write_cost_rows_or_mutate_ledger(
    conn: psycopg.Connection,
) -> None:
    job = job_new("job-decisions-1", url_source("https://example.com/stream.mp4"))
    insert_job(conn, job)

    records = ingest_decisions(DECISIONS_FIXTURE)
    assert len(records) == 2

    stored_job = fetch_job(conn, job.id)
    assert stored_job is not None
    assert stored_job.status is JobStatus.PENDING

    for table, expected_count in (
        ("cost_ledger", 0),
        ("jobs", 1),
        ("signals", 0),
        ("decisions", 0),
        ("generated_clips", 0),
        ("uploads", 0),
    ):
        row = conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()
        assert row is not None
        assert int(row["n"]) == expected_count, f"{table} must not be mutated"


def test_ingest_tray_with_only_seam_and_decisions_writes_no_cost_rows_and_does_not_fail_job(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    shutil.copyfile(SEAM_FIXTURE, tmp_path / "seam_telemetry.json")
    shutil.copyfile(DECISIONS_FIXTURE, tmp_path / "decisions.json")

    job = job_new("job-tray-seam-only", url_source("https://example.com/stream.mp4"))
    insert_job(conn, job)

    result = ingest_tray(conn, tmp_path, job_id=job.id)

    assert result.cost_rows == ()
    assert result.seam is not None
    assert result.seam.mismatch_count == 3
    assert result.seam.fails_align is False
    assert len(result.decisions) == 2

    stored_job = fetch_job(conn, job.id)
    assert stored_job is not None
    assert stored_job.status is JobStatus.PENDING

    for table, expected_count in (
        ("cost_ledger", 0),
        ("jobs", 1),
        ("signals", 0),
        ("decisions", 0),
        ("generated_clips", 0),
        ("uploads", 0),
    ):
        row = conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()
        assert row is not None
        assert int(row["n"]) == expected_count, f"{table} must not be mutated"


def test_ingest_tray_runs_script_seam_and_decisions_together_without_extra_cost_rows(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    shutil.copyfile(SCRIPT_FIXTURE, tmp_path / "script_telemetry.json")
    shutil.copyfile(SEAM_FIXTURE, tmp_path / "seam_telemetry.json")
    shutil.copyfile(DECISIONS_FIXTURE, tmp_path / "decisions.json")

    result = ingest_tray(conn, tmp_path, fixture_id="fixture-tray-1")

    assert len(result.cost_rows) == 3
    assert fetch_cost_rows(conn, fixture_id="fixture-tray-1") == result.cost_rows
    assert result.seam is not None
    assert result.seam.mismatch_count == 3
    assert result.seam.fails_align is False
    assert len(result.decisions) == 2


def test_ingest_real_vertical_slice_decisions_and_tray(
    conn: psycopg.Connection,
) -> None:
    decisions_path = REAL_SLICE_TRAY / "decisions.json"
    if not decisions_path.is_file():
        pytest.skip(f"real vertical-slice tray not present: {REAL_SLICE_TRAY}")

    decisions = ingest_decisions(decisions_path)
    assert len(decisions) == 1
    first = decisions[0]
    assert first.start == pytest.approx(0.1)
    assert first.end == pytest.approx(60.04)
    assert first.chooser == "selector"
    assert first.score == pytest.approx(0.95)
    assert first.cells == {
        "semantic": pytest.approx(0.95),
        "chat": pytest.approx(0.0),
        "vision": pytest.approx(0.0),
    }
    assert "peak intensity" in first.reason.lower()
    assert "competitive match" in first.reason.lower()

    result = ingest_tray(conn, REAL_SLICE_TRAY, job_id=REAL_SLICE_JOB_ID)
    assert len(result.cost_rows) == 1
    assert fetch_cost_rows(conn, job_id=REAL_SLICE_JOB_ID) == result.cost_rows
    assert result.seam is not None
    assert result.seam.mismatch_count == 0
    assert result.seam.fails_align is False
    assert len(result.decisions) == 1
