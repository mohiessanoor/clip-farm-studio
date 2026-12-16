"""Stage 7 M2: ingest script_telemetry.json into the Postgres cost ledger."""

import json
import os
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.cost import CostError, CostRow
from domain.job import JobStatus, job_new
from domain.source import url_source
from eval.ingest import ingest_script_telemetry
from ledger import ensure_schema, fetch_cost_rows, fetch_job, insert_job

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = Path(__file__).resolve().parent / "data" / "script_telemetry_sample.json"
REAL_SLICE_JOB_ID = "2b7089967ffc4ebab0d13ae19c89d886"
REAL_SLICE_PATH = (
    ROOT
    / "out"
    / f"render_vertical_slice_src_{REAL_SLICE_JOB_ID}"
    / "script_telemetry.json"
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


def test_ingest_script_telemetry_writes_one_cost_row_per_attempt_for_fixture(
    conn: psycopg.Connection,
) -> None:
    written = ingest_script_telemetry(
        conn, FIXTURE_PATH, fixture_id="fixture-script-1"
    )
    fetched = fetch_cost_rows(conn, fixture_id="fixture-script-1")

    expected = (
        CostRow(
            provider="workers-ai whisper-large-v3-turbo",
            model="@cf/openai/whisper-large-v3-turbo",
            fixture_id="fixture-script-1",
            job_id=None,
            billed_units=46.633,
            unit_kind="neurons",
            estimated_usd=0.0,
            wall_seconds=None,
            http_status=429,
            succeeded=False,
        ),
        CostRow(
            provider="gemini-2.5-flash",
            model="gemini-2.5-flash",
            fixture_id="fixture-script-1",
            job_id=None,
            billed_units=None,
            unit_kind=None,
            estimated_usd=None,
            wall_seconds=None,
            http_status=503,
            succeeded=False,
        ),
        CostRow(
            provider="assemblyai universal-2",
            model="universal-2",
            fixture_id="fixture-script-1",
            job_id=None,
            billed_units=60.0,
            unit_kind="audio_seconds",
            estimated_usd=0.0025,
            wall_seconds=None,
            http_status=200,
            succeeded=True,
        ),
    )

    assert len(written) == 3
    assert written == expected
    assert fetched == expected


def test_ingest_script_telemetry_preserves_unknown_billed_fields_as_sql_null(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    ingest_script_telemetry(conn, FIXTURE_PATH, fixture_id="fixture-nulls")
    raw_null = conn.execute(
        """
        SELECT billed_units, unit_kind, estimated_usd
        FROM cost_ledger
        WHERE fixture_id = %s AND provider = %s
        """,
        ("fixture-nulls", "gemini-2.5-flash"),
    ).fetchone()
    assert raw_null is not None
    assert raw_null["billed_units"] is None
    assert raw_null["unit_kind"] is None
    assert raw_null["estimated_usd"] is None

    omitted_path = tmp_path / "script_telemetry.json"
    omitted_path.write_text(
        json.dumps(
            {
                "kind": "script_telemetry",
                "tiles": [],
                "attempts": [
                    {
                        "clip": "clip_000.flac",
                        "ear": "deepseek",
                        "model": "deepseek",
                        "role": "success",
                        "detail": "returned words",
                        "http_status": 200,
                        "api_calls": 1,
                        "rate_limited_calls": 0,
                        "audio_seconds": 30.0,
                    }
                ],
                "summary": {
                    "api_calls": 1,
                    "rate_limited_calls": 0,
                    "success_ears": {"deepseek": 1},
                    "failure_ears": {},
                    "estimated_cost_usd": None,
                },
            }
        ),
        encoding="utf-8",
    )

    ingest_script_telemetry(conn, omitted_path, fixture_id="fixture-omitted")
    raw_omitted = conn.execute(
        """
        SELECT billed_units, unit_kind, estimated_usd, succeeded
        FROM cost_ledger
        WHERE fixture_id = %s
        """,
        ("fixture-omitted",),
    ).fetchone()
    assert raw_omitted is not None
    assert raw_omitted["billed_units"] is None
    assert raw_omitted["unit_kind"] is None
    assert raw_omitted["estimated_usd"] is None
    assert raw_omitted["succeeded"] is True


def test_ingest_script_telemetry_does_not_mutate_jobs_signals_decisions_or_clips(
    conn: psycopg.Connection,
) -> None:
    job = job_new("job-ingest-1", url_source("https://example.com/stream.mp4"))
    insert_job(conn, job)

    written = ingest_script_telemetry(conn, FIXTURE_PATH, job_id=job.id)
    assert len(written) == 3
    assert all(row.job_id == job.id and row.fixture_id is None for row in written)
    assert fetch_cost_rows(conn, job_id=job.id) == written

    stored_job = fetch_job(conn, job.id)
    assert stored_job is not None
    assert stored_job.status is JobStatus.PENDING
    assert stored_job.clips == ()

    for table, expected_count in (
        ("jobs", 1),
        ("signals", 0),
        ("decisions", 0),
        ("generated_clips", 0),
        ("uploads", 0),
    ):
        row = conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()
        assert row is not None
        assert int(row["n"]) == expected_count, f"{table} must not be mutated by ingest"


def test_ingest_script_telemetry_uses_baked_json_estimate_without_repricing(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    baked_path = tmp_path / "script_telemetry.json"
    baked_path.write_text(
        json.dumps(
            {
                "kind": "script_telemetry",
                "tiles": [],
                "attempts": [
                    {
                        "clip": "clip_000.flac",
                        "ear": "workers-ai whisper-large-v3-turbo",
                        "model": "@cf/openai/whisper-large-v3-turbo",
                        "role": "success",
                        "detail": "returned words",
                        "http_status": 200,
                        "api_calls": 1,
                        "rate_limited_calls": 0,
                        "audio_seconds": 60.0,
                        "billed_unit": "neurons",
                        "billed_amount": 46.633,
                        "estimated_cost_usd": 0.123456,
                    }
                ],
                "summary": {
                    "api_calls": 1,
                    "rate_limited_calls": 0,
                    "success_ears": {"workers-ai whisper-large-v3-turbo": 1},
                    "failure_ears": {},
                    "estimated_cost_usd": 0.123456,
                },
            }
        ),
        encoding="utf-8",
    )

    rows = ingest_script_telemetry(conn, baked_path, fixture_id="fixture-baked-rate")
    assert len(rows) == 1
    assert rows[0].estimated_usd == pytest.approx(0.123456)


def test_ingest_script_telemetry_requires_job_id_or_fixture_id(
    conn: psycopg.Connection,
) -> None:
    with pytest.raises(CostError):
        ingest_script_telemetry(conn, FIXTURE_PATH)


def test_ingest_script_telemetry_rejects_non_script_telemetry_kind(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    seam_path = tmp_path / "seam_telemetry.json"
    seam_path.write_text(
        json.dumps({"kind": "seam_telemetry", "mismatch_count": 0, "samples": []}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        ingest_script_telemetry(conn, seam_path, fixture_id="fixture-wrong-kind")


def test_ingest_script_telemetry_missing_role_persists_succeeded_as_sql_null(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    path = tmp_path / "script_telemetry.json"
    path.write_text(
        json.dumps(
            {
                "kind": "script_telemetry",
                "attempts": [{"ear": "deepseek", "model": "deepseek"}],
            }
        ),
        encoding="utf-8",
    )
    ingest_script_telemetry(conn, path, fixture_id="fixture-no-role")
    raw = conn.execute(
        "SELECT succeeded FROM cost_ledger WHERE fixture_id = %s",
        ("fixture-no-role",),
    ).fetchone()
    assert raw is not None
    assert raw["succeeded"] is None


def test_ingest_real_vertical_slice_script_telemetry(
    conn: psycopg.Connection,
) -> None:
    if not REAL_SLICE_PATH.is_file():
        pytest.skip(f"real vertical-slice tray not present: {REAL_SLICE_PATH}")

    written = ingest_script_telemetry(conn, REAL_SLICE_PATH, job_id=REAL_SLICE_JOB_ID)
    fetched = fetch_cost_rows(conn, job_id=REAL_SLICE_JOB_ID)

    assert len(written) == 1
    assert fetched == written

    row = fetched[0]
    assert row.provider == "workers-ai whisper-large-v3-turbo"
    assert row.model == "@cf/openai/whisper-large-v3-turbo"
    assert row.job_id == REAL_SLICE_JOB_ID
    assert row.fixture_id is None
    assert row.unit_kind == "neurons"
    assert row.billed_units == pytest.approx(54.385)
    assert row.estimated_usd == pytest.approx(0.000598)
    assert row.http_status == 200
    assert row.succeeded is True
