"""Stage 7 M5: eval harness run against existing trays and injected cooks."""

import ast
import json
import os
import shutil
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.job import JobStatus, job_new
from domain.source import url_source
from eval.fixtures import EvalFixture
from eval.harness import HarnessResult, run_harness
from ledger import ensure_schema, fetch_cost_rows, fetch_job, insert_job, search_eval_reports

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(__file__).resolve().parent / "data"
CATALOG_PATH = DATA_DIR / "fixtures_catalog.json"
SCRIPT_FIXTURE = DATA_DIR / "script_telemetry_sample.json"
SEAM_FIXTURE = DATA_DIR / "seam_telemetry_sample.json"
DECISIONS_FIXTURE = DATA_DIR / "decisions_sample.json"

REAL_SLICE_JOB_ID = "2b7089967ffc4ebab0d13ae19c89d886"
REAL_SLICE_FIXTURE_ID = "vertical-slice-2b708996"
REAL_SLICE_TRAY = ROOT / "out" / f"render_vertical_slice_src_{REAL_SLICE_JOB_ID}"

EXPECTED_STEP_NAMES = ("probe", "script", "align", "select", "cut", "frame")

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
        connection.execute("TRUNCATE jobs, cost_ledger, eval_reports CASCADE")
        yield connection


def _imported_modules_and_names(path: Path) -> tuple[set[str], set[str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
                modules.add(alias.name.split(".")[0])
                names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
            modules.add(node.module.split(".")[0])
            for alias in node.names:
                names.add(alias.name)
    return modules, names


def _copy_sample_tray(destination: Path) -> Path:
    destination.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SCRIPT_FIXTURE, destination / "script_telemetry.json")
    shutil.copyfile(SEAM_FIXTURE, destination / "seam_telemetry.json")
    shutil.copyfile(DECISIONS_FIXTURE, destination / "decisions.json")
    return destination


def test_run_harness_evaluates_existing_vertical_slice_tray_without_calling_cook(
    conn: psycopg.Connection,
) -> None:
    required = (
        REAL_SLICE_TRAY / "audio.wav",
        REAL_SLICE_TRAY / "script_telemetry.json",
        REAL_SLICE_TRAY / "seam_telemetry.json",
        REAL_SLICE_TRAY / "decisions.json",
    )
    if not all(path.is_file() for path in required):
        pytest.skip(f"real vertical-slice tray not present: {REAL_SLICE_TRAY}")

    existing_job = job_new(
        REAL_SLICE_JOB_ID, url_source("https://example.com/vertical-slice.mp4")
    )
    insert_job(conn, existing_job)

    cook_called = False

    def fail_if_cook_called(_fixture: EvalFixture) -> Path:
        nonlocal cook_called
        cook_called = True
        raise AssertionError("cook must not be called when cooked_trays supplies the tray")

    results = run_harness(
        conn,
        CATALOG_PATH,
        cooked_trays={REAL_SLICE_FIXTURE_ID: REAL_SLICE_TRAY},
        cook=fail_if_cook_called,
    )

    assert cook_called is False
    assert isinstance(results, tuple)
    assert len(results) == 1

    result = results[0]
    assert isinstance(result, HarnessResult)
    assert result.fixture_id == REAL_SLICE_FIXTURE_ID
    assert result.completed is True
    assert result.error is None
    assert result.clip_count == 1

    cost_rows = fetch_cost_rows(conn, fixture_id=REAL_SLICE_FIXTURE_ID)
    assert len(cost_rows) == 1
    cost_row = cost_rows[0]
    assert cost_row.provider == "workers-ai whisper-large-v3-turbo"
    assert cost_row.model == "@cf/openai/whisper-large-v3-turbo"
    assert cost_row.unit_kind == "neurons"
    assert cost_row.billed_units == pytest.approx(54.385)
    assert cost_row.estimated_usd == pytest.approx(0.000598)
    assert cost_row.http_status == 200
    assert cost_row.succeeded is True

    assert result.telemetry is not None
    assert result.telemetry.seam is not None
    assert result.telemetry.seam.mismatch_count == 0
    assert result.telemetry.seam.fails_align is False
    assert len(result.telemetry.decisions) == 1
    decision = result.telemetry.decisions[0]
    assert decision.score == pytest.approx(0.95)
    assert decision.chooser == "selector"
    assert "peak intensity" in decision.reason.lower()

    payload = result.to_dict()
    assert json.loads(json.dumps(payload)) == payload
    assert payload["fixture_id"] == REAL_SLICE_FIXTURE_ID
    assert payload["completed"] is True
    assert payload["error"] is None
    assert payload["clip_count"] == 1
    assert payload["seam_telemetry"]["mismatch_count"] == 0
    assert len(payload["decisions"]) == 1
    assert payload["decisions"][0]["score"] == pytest.approx(0.95)
    assert payload["decisions"][0]["chooser"] == "selector"
    assert "peak intensity" in payload["decisions"][0]["reason"].lower()

    stored_job = fetch_job(conn, REAL_SLICE_JOB_ID)
    assert stored_job is not None
    assert stored_job.status is JobStatus.PENDING
    assert stored_job.clips == ()

    uploads_row = conn.execute("SELECT count(*) AS n FROM uploads").fetchone()
    assert uploads_row is not None
    assert int(uploads_row["n"]) == 0


def test_run_harness_records_failed_fixture_with_named_error_when_cook_raises(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    media = tmp_path / "broken.mp4"
    media.write_bytes(b"fake-media")
    fixture = EvalFixture(
        id="broken-fixture",
        media_path=media,
        duration_seconds=60.0,
    )

    def failing_cook(_fixture: EvalFixture) -> Path:
        raise RuntimeError("align failed: non-English first 30s")

    results = run_harness(conn, (fixture,), cook=failing_cook)

    assert len(results) == 1
    result = results[0]
    assert result.fixture_id == "broken-fixture"
    assert result.completed is False
    assert result.error is not None
    assert "align failed: non-English first 30s" in result.error
    assert result.clip_count == 0

    payload = result.to_dict()
    assert json.loads(json.dumps(payload)) == payload
    assert payload["completed"] is False
    assert "align failed: non-English first 30s" in payload["error"]

    assert fetch_cost_rows(conn, fixture_id="broken-fixture") == ()
    stored = search_eval_reports(conn, fixture_id="broken-fixture")
    assert len(stored) == 1
    assert stored[0]["completed"] is False
    assert stored[0]["error"] is not None
    assert "align failed: non-English first 30s" in stored[0]["error"]
    uploads_row = conn.execute("SELECT count(*) AS n FROM uploads").fetchone()
    assert uploads_row is not None
    assert int(uploads_row["n"]) == 0


def test_run_harness_injected_cook_success_emits_per_step_wall_times_and_clip_count(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    media = tmp_path / "stream.mp4"
    media.write_bytes(b"fake-media")
    fixture = EvalFixture(
        id="cooked-ok",
        media_path=media,
        duration_seconds=60.0,
    )

    def fake_cook(_fixture: EvalFixture) -> Path:
        return _copy_sample_tray(tmp_path / "tray_ok")

    results = run_harness(conn, (fixture,), cook=fake_cook)

    assert len(results) == 1
    result = results[0]
    assert result.fixture_id == "cooked-ok"
    assert result.completed is True
    assert result.error is None
    assert result.clip_count == 2

    payload = result.to_dict()
    assert json.loads(json.dumps(payload)) == payload
    assert payload["completed"] is True
    assert payload["clip_count"] == 2

    steps = payload["steps"]
    assert set(steps.keys()) == set(EXPECTED_STEP_NAMES)
    for step_name in EXPECTED_STEP_NAMES:
        step_entry = steps[step_name]
        assert "wall_seconds" in step_entry
        wall = step_entry["wall_seconds"]
        assert wall is None or (isinstance(wall, (int, float)) and wall >= 0.0)

    assert steps["script"]["ear"] == "assemblyai universal-2"
    assert steps["script"]["model"] == "universal-2"
    assert steps["script"]["fallback_ran"] is True

    stored = search_eval_reports(conn, fixture_id="cooked-ok")
    assert len(stored) == 1
    assert stored[0]["completed"] is True
    assert stored[0]["clip_count"] == 2
    assert stored[0]["steps"]["script"]["ear"] == "assemblyai universal-2"

    cost_rows = fetch_cost_rows(conn, fixture_id="cooked-ok")
    assert len(cost_rows) == 3
    gemini_row = next(row for row in cost_rows if row.provider == "gemini-2.5-flash")
    assert gemini_row.billed_units is None
    assert gemini_row.unit_kind is None
    assert gemini_row.estimated_usd is None


def test_eval_harness_ast_forbids_upload_publisher_door_and_selector_weights() -> None:
    harness_path = ROOT / "eval" / "harness.py"
    assert harness_path.is_file(), "eval/harness.py must exist"

    source = harness_path.read_text(encoding="utf-8")
    assert "publisher_for" not in source, "eval/harness.py must not mention publisher_for"

    modules, names = _imported_modules_and_names(harness_path)
    forbidden_modules = {
        "upload",
        "publisher",
        "door",
        "rail",
        "ledger.uploads",
        "workshop.select",
    }
    assert not (modules & forbidden_modules), (
        f"eval/harness.py must not import forbidden modules: {modules & forbidden_modules}"
    )
    assert "publisher_for" not in names
    assert "WEIGHTS" not in names


def test_eval_harness_ingests_costs_via_eval_ingest_without_second_pricing_card(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    harness_path = ROOT / "eval" / "harness.py"
    assert harness_path.is_file(), "eval/harness.py must exist"

    modules, names = _imported_modules_and_names(harness_path)
    assert "eval.ingest" in modules, "eval/harness.py must delegate cost ingest to eval.ingest"
    assert bool({"ingest_tray", "ingest_script_telemetry"} & names), (
        "eval/harness.py must call ingest_tray or ingest_script_telemetry"
    )
    assert "aigateway" not in modules and "aigateway.quotas" not in modules, (
        "eval/harness.py must not import aigateway.quotas or build a second pricing card"
    )

    media = tmp_path / "baked.mp4"
    media.write_bytes(b"fake-media")
    fixture = EvalFixture(id="baked-cost", media_path=media, duration_seconds=60.0)
    tray = tmp_path / "tray_baked"
    tray.mkdir()
    (tray / "script_telemetry.json").write_text(
        json.dumps(
            {
                "kind": "script_telemetry",
                "tiles": [
                    {
                        "clip": "clip_000.flac",
                        "winner": "workers-ai whisper-large-v3-turbo",
                        "model": "@cf/openai/whisper-large-v3-turbo",
                        "audio_seconds": 60.0,
                        "fallback": [],
                    }
                ],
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
                        "estimated_cost_usd": 0.777777,
                    },
                    {
                        "clip": "clip_000.flac",
                        "ear": "gemini-2.5-flash",
                        "model": "gemini-2.5-flash",
                        "role": "failure",
                        "detail": "HTTP 503",
                        "http_status": 503,
                        "api_calls": 1,
                        "rate_limited_calls": 0,
                        "audio_seconds": 60.0,
                        "billed_unit": None,
                        "billed_amount": None,
                        "estimated_cost_usd": None,
                    },
                ],
                "summary": {
                    "api_calls": 2,
                    "rate_limited_calls": 0,
                    "success_ears": {"workers-ai whisper-large-v3-turbo": 1},
                    "failure_ears": {"gemini-2.5-flash": 1},
                    "estimated_cost_usd": 0.777777,
                },
            }
        ),
        encoding="utf-8",
    )

    results = run_harness(conn, (fixture,), cooked_trays={"baked-cost": tray})
    assert len(results) == 1
    assert results[0].completed is True

    rows = fetch_cost_rows(conn, fixture_id="baked-cost")
    assert len(rows) == 2
    assert rows[0].estimated_usd == pytest.approx(0.777777)
    assert rows[1].billed_units is None
    assert rows[1].unit_kind is None
    assert rows[1].estimated_usd is None


def test_run_harness_missing_tray_path_is_failed_fixture_not_completed(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    media = tmp_path / "missing.mp4"
    media.write_bytes(b"fake-media")
    fixture = EvalFixture(id="missing-tray", media_path=media, duration_seconds=60.0)
    missing = tmp_path / "does_not_exist"

    from_map = run_harness(conn, (fixture,), cooked_trays={"missing-tray": missing})
    from_cook = run_harness(conn, (fixture,), cook=lambda _f: missing)

    for results in (from_map, from_cook):
        assert len(results) == 1
        result = results[0]
        assert result.completed is False
        assert result.error is not None
        assert "tray" in result.error
        assert result.clip_count == 0
    assert fetch_cost_rows(conn, fixture_id="missing-tray") == ()


def test_run_harness_ingest_failure_is_failed_fixture_and_later_fixtures_still_run(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    first_media = tmp_path / "first.mp4"
    second_media = tmp_path / "second.mp4"
    first_media.write_bytes(b"fake-media")
    second_media.write_bytes(b"fake-media")
    first = EvalFixture(id="bad-telemetry", media_path=first_media, duration_seconds=60.0)
    second = EvalFixture(id="good-telemetry", media_path=second_media, duration_seconds=60.0)

    bad_tray = tmp_path / "tray_bad"
    bad_tray.mkdir()
    (bad_tray / "script_telemetry.json").write_text("{not valid json", encoding="utf-8")
    good_tray = _copy_sample_tray(tmp_path / "tray_good")

    results = run_harness(
        conn,
        (first, second),
        cooked_trays={"bad-telemetry": bad_tray, "good-telemetry": good_tray},
    )

    assert len(results) == 2
    failed, completed = results
    assert failed.fixture_id == "bad-telemetry"
    assert failed.completed is False
    assert failed.error is not None
    assert "JSONDecodeError" in failed.error
    assert failed.clip_count == 0
    assert fetch_cost_rows(conn, fixture_id="bad-telemetry") == ()

    assert completed.fixture_id == "good-telemetry"
    assert completed.completed is True
    assert completed.error is None
    assert len(fetch_cost_rows(conn, fixture_id="good-telemetry")) == 3
