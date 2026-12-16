"""Stage 7 M3: ingest seam_telemetry.json without failing jobs or inventing zero costs."""

import json
import os
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.job import JobStatus, job_new
from domain.source import url_source
from eval.ingest import ingest_seam_telemetry
from ledger import ensure_schema, fetch_cost_rows, fetch_job, insert_job

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = Path(__file__).resolve().parent / "data" / "seam_telemetry_sample.json"
REAL_SLICE_JOB_ID = "2b7089967ffc4ebab0d13ae19c89d886"
REAL_SLICE_SEAM_PATH = (
    ROOT
    / "out"
    / f"render_vertical_slice_src_{REAL_SLICE_JOB_ID}"
    / "seam_telemetry.json"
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
def conn():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as connection:
        connection.execute("TRUNCATE jobs, cost_ledger CASCADE")
        yield connection


def test_ingest_seam_telemetry_reads_mismatch_count_samples_and_fails_align() -> None:
    record = ingest_seam_telemetry(FIXTURE_PATH)

    assert record.mismatch_count == 3
    assert record.fails_align is False
    assert len(record.samples) == 2

    first, second = record.samples
    assert first["incoming"] == "goodbye"
    assert first["kept"] == ["hello"]
    assert first["start"] == pytest.approx(590.0)
    assert first["end"] == pytest.approx(590.4)

    assert second["incoming"] == "orphan"
    assert second["kept"] == []
    assert second["start"] == pytest.approx(591.2)
    assert second["end"] == pytest.approx(591.5)


def test_seam_mismatches_do_not_fail_job_or_write_zero_cost_rows(
    conn: psycopg.Connection,
) -> None:
    job = job_new("job-seam-1", url_source("https://example.com/stream.mp4"))
    insert_job(conn, job)

    record = ingest_seam_telemetry(FIXTURE_PATH)
    assert record.mismatch_count == 3
    assert record.fails_align is False

    stored_job = fetch_job(conn, job.id)
    assert stored_job is not None
    assert stored_job.status is JobStatus.PENDING

    assert fetch_cost_rows(conn, job_id=job.id) == ()
    cost_count = conn.execute("SELECT count(*) AS n FROM cost_ledger").fetchone()
    assert cost_count is not None
    assert int(cost_count["n"]) == 0


def test_ingest_seam_telemetry_rejects_non_seam_payload(tmp_path: Path) -> None:
    wrong_kind = tmp_path / "seam_telemetry.json"
    wrong_kind.write_text(
        json.dumps({"kind": "script_telemetry", "mismatch_count": 0, "fails_align": False, "samples": []}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        ingest_seam_telemetry(wrong_kind)


def test_ingest_real_vertical_slice_seam_telemetry() -> None:
    if not REAL_SLICE_SEAM_PATH.is_file():
        pytest.skip(f"real vertical-slice seam telemetry not present: {REAL_SLICE_SEAM_PATH}")

    record = ingest_seam_telemetry(REAL_SLICE_SEAM_PATH)
    assert record.mismatch_count == 0
    assert record.fails_align is False
    assert record.samples == ()
