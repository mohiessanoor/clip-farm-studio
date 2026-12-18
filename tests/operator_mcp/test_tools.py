"""Operator MCP tools read the ledger and refuse mutations."""

import json
import os
from io import StringIO
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

from domain.cost import CostRow
from domain.candidate import Candidate, CandidateKind, CandidateState, Platform
from domain.clip import Clip
from domain.decision import Chooser, Decision
from datetime import datetime, timezone

from domain.job import CurrentStep, job_at_step, job_complete, job_fail, job_new
from domain.signal import SignalKind
from domain.source import url_source
from domain.span import Span
from domain.upload import Platform as UploadPlatform
from domain.upload import Upload, UploadStatus
from ledger import (
    ensure_schema,
    insert_job,
    save_candidate,
    save_cost_rows,
    save_decisions,
    save_eval_report,
    save_job,
    save_upload,
)
from operator_mcp.server import serve
from operator_mcp.tools import InspectError, call_tool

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
        connection.execute(
            "TRUNCATE jobs, discovery_candidates, cost_ledger, eval_reports CASCADE"
        )
        yield connection


def _clip(path: Path) -> Clip:
    return Clip(start=0.1, end=60.0, text="peak intensity", path=path)


def _decision(reason: str, score: float = 0.95) -> Decision:
    return Decision(
        span=Span(start=0.1, end=60.0, text="peak intensity"),
        cells={
            SignalKind.SEMANTIC: 0.95,
            SignalKind.CHAT: 0.0,
            SignalKind.VISION: 0.0,
        },
        score=score,
        chooser=Chooser.SELECTOR,
        reason=reason,
    )


def test_job_status_and_ledger_search_are_read_only(conn: psycopg.Connection, tmp_path: Path) -> None:
    pending = job_new("job-inspect-1", url_source("https://example.com/a.mp4"))
    insert_job(conn, pending)
    cooking = job_at_step(pending, CurrentStep.ALIGN)
    save_job(conn, cooking)

    status = call_tool(conn, "job.status", {"job_id": "job-inspect-1"})
    assert status is not None
    assert status["status"] == "PROCESSING"
    assert status["current_step"] == "align"
    assert status["events"] == ()

    jobs = call_tool(conn, "ledger.search", {"needle": "inspect", "kind": "jobs"})
    assert any(row["id"] == "job-inspect-1" for row in jobs)

    before = conn.execute("SELECT status FROM jobs WHERE id = %s", ("job-inspect-1",)).fetchone()
    assert before is not None
    assert before["status"] == "PROCESSING"


def test_ledger_search_decisions_explains_rejection_reason(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    job = job_new("job-reason-1", url_source("https://example.com/b.mp4"))
    insert_job(conn, job)
    save_job(conn, job_at_step(job, CurrentStep.RENDER))
    finished = job_complete(
        job_at_step(job, CurrentStep.RENDER),
        (_clip(tmp_path / "clip.mp4"),),
    )
    save_job(conn, finished)
    save_decisions(
        conn,
        finished.id,
        (_decision("It captures the peak intensity of the match."),),
    )

    rows = call_tool(
        conn, "ledger.search", {"needle": "peak intensity", "kind": "decisions"}
    )
    assert len(rows) == 1
    assert rows[0]["job_id"] == "job-reason-1"
    assert "peak intensity" in rows[0]["reason"]
    assert rows[0]["chooser"] == "selector"

    only_that_job = call_tool(
        conn, "decision.search", {"needle": "", "job_id": "job-reason-1"}
    )
    assert len(only_that_job) == 1
    assert only_that_job[0]["job_id"] == "job-reason-1"
    assert "peak intensity" in only_that_job[0]["reason"]


def test_ledger_search_lists_failed_jobs(conn: psycopg.Connection) -> None:
    job = job_new("job-failed-today", url_source("https://example.com/fail.mp4"))
    insert_job(conn, job)
    save_job(conn, job_fail(job_at_step(job, CurrentStep.ALIGN), "align failed: non-English"))
    rows = call_tool(
        conn,
        "ledger.search",
        {"needle": "", "kind": "jobs", "status": "FAILED"},
    )
    assert any(row["id"] == "job-failed-today" for row in rows)
    assert all(row["status"] == "FAILED" for row in rows)


def test_job_search_lists_completed_when_a_clip_span_is_illegal(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    job = job_new("job-completed-illegal-clip", url_source("https://example.com/ok.mp4"))
    insert_job(conn, job)
    save_job(
        conn,
        job_complete(
            job_at_step(job, CurrentStep.RENDER),
            (Clip(start=0, end=60, text="spoken", path=tmp_path / "clip.mp4"),),
        ),
    )
    conn.execute(
        "UPDATE generated_clips SET end_seconds = start_seconds + 1 WHERE job_id = %s",
        ("job-completed-illegal-clip",),
    )
    conn.commit()
    rows = call_tool(conn, "job.search", {"needle": "", "status": "COMPLETED"})
    assert any(row["id"] == "job-completed-illegal-clip" for row in rows)
    assert all(row["status"] == "COMPLETED" for row in rows)


def test_job_search_names_the_stream_from_the_admitted_creator(
    conn: psycopg.Connection,
) -> None:
    job = job_new("job-named-stream", url_source("https://www.twitch.tv/shroud"))
    insert_job(conn, job)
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
            state=CandidateState.ADMITTED,
            kind=CandidateKind.LIVE,
            job_id=job.id,
        ),
    )
    rows = call_tool(conn, "job.search", {"needle": "job-named-stream"})
    assert rows[0]["id"] == "job-named-stream"
    assert rows[0]["stream"] == "shroud"


def test_candidate_search_by_creator(conn: psycopg.Connection) -> None:
    save_candidate(
        conn,
        Candidate(
            id="cand-x",
            platform=Platform.TWITCH,
            url="https://www.twitch.tv/creatorx",
            title="ranked night",
            creator="CreatorX",
            discovered_at=datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc),
            viewer_count=12,
            language="en",
            state=CandidateState.PASSED,
            kind=CandidateKind.LIVE,
        ),
    )
    rows = call_tool(conn, "candidate.search", {"creator": "CreatorX"})
    assert len(rows) == 1
    assert rows[0]["id"] == "cand-x"
    assert rows[0]["state"] == "passed"
    jobs = conn.execute("SELECT count(*) AS n FROM jobs").fetchone()
    assert jobs is not None
    assert int(jobs["n"]) == 0


def test_upload_history_lists_failures(conn: psycopg.Connection, tmp_path: Path) -> None:
    job = job_new("job-up-1", url_source("https://example.com/c.mp4"))
    insert_job(conn, job)
    save_upload(
        conn,
        Upload(
            job_id=job.id,
            clip_id="0",
            platform=UploadPlatform.YOUTUBE,
            status=UploadStatus.FAILED,
            error="quota",
            public_url=None,
        ),
    )
    rows = call_tool(conn, "upload.history", {"status": "failed", "hours": 24})
    assert len(rows) == 1
    assert rows[0]["job_id"] == "job-up-1"
    assert rows[0]["status"] == "failed"
    assert rows[0]["error"] == "quota"


def test_shelf_list_returns_publish_carry_remove(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    for index in range(3):
        job_id = f"job-shelf-{index}"
        job = job_new(job_id, url_source(f"https://example.com/{index}.mp4"))
        insert_job(conn, job)
        cooking = job_at_step(job, CurrentStep.RENDER)
        save_job(conn, cooking)
        clip = _clip(tmp_path / f"clip_{index}.mp4")
        save_job(conn, job_complete(cooking, (clip,)))
        save_decisions(conn, job_id, (_decision("kept window", score=1.0 - index * 0.1),))

    shelf = call_tool(conn, "shelf.list", {})
    assert set(shelf.keys()) == {"publish", "carry", "remove"}
    assert len(shelf["publish"]) == 3
    assert all("score" in item for item in shelf["publish"])


def test_shelf_list_picks_the_higher_scoring_clip(
    conn: psycopg.Connection, tmp_path: Path
) -> None:
    job = job_new("job-shelf-two", url_source("https://example.com/two.mp4"))
    insert_job(conn, job)
    cooking = job_at_step(job, CurrentStep.RENDER)
    save_job(conn, cooking)
    first, second = _clip(tmp_path / "first.mp4"), _clip(tmp_path / "second.mp4")
    save_job(conn, job_complete(cooking, (first, second)))
    save_decisions(conn, job.id, (_decision("weak", score=0.2), _decision("strong", score=0.9)))

    shelf = call_tool(conn, "shelf.list", {})
    assert [item["path"] for item in shelf["publish"]] == [str(second.path)]
    assert shelf["publish"][0]["score"] == 0.9


def test_cost_summarize_counts_failures_by_model_without_writes(
    conn: psycopg.Connection,
) -> None:
    save_cost_rows(
        conn,
        (
            CostRow(
                provider="workers-ai",
                model="whisper-a",
                fixture_id="fixture-cost-a",
                estimated_usd=0.01,
                http_status=200,
                succeeded=True,
            ),
            CostRow(
                provider="assemblyai",
                model="whisper-b",
                fixture_id="fixture-cost-a",
                estimated_usd=0.02,
                http_status=429,
                succeeded=False,
            ),
            CostRow(
                provider="assemblyai",
                model="whisper-b",
                fixture_id="fixture-cost-b",
                estimated_usd=0.03,
                http_status=500,
                succeeded=False,
            ),
        ),
    )
    before = conn.execute("SELECT count(*) AS n FROM cost_ledger").fetchone()
    rows = call_tool(conn, "cost.summarize", {"group_by": "model"})
    assert isinstance(rows, tuple)
    by_name = {row["model"]: row for row in rows}
    assert by_name["whisper-b"]["failures"] == 2
    assert by_name["whisper-b"]["calls"] == 2
    assert by_name["whisper-a"]["failures"] == 0
    found = call_tool(conn, "cost.search", {"needle": "whisper-b", "succeeded": False})
    assert len(found) == 2
    after = conn.execute("SELECT count(*) AS n FROM cost_ledger").fetchone()
    assert before is not None and after is not None
    assert int(after["n"]) == int(before["n"])


def test_harness_report_reads_stored_output_without_writes(
    conn: psycopg.Connection,
) -> None:
    save_eval_report(
        conn,
        {
            "fixture_id": "cooked-ok",
            "completed": True,
            "error": None,
            "clip_count": 2,
            "steps": {"script": {"ear": "assemblyai universal-2"}},
            "seam_telemetry": None,
            "decisions": [{"start": 1.0, "end": 2.0, "text": "peak", "score": 0.9}],
            "script_telemetry": {"tiles": []},
        },
    )
    before = conn.execute("SELECT count(*) AS n FROM eval_reports").fetchone()
    rows = call_tool(conn, "harness.report", {"needle": "cooked-ok"})
    assert isinstance(rows, tuple)
    assert len(rows) == 1
    report = rows[0]
    assert report["fixture_id"] == "cooked-ok"
    assert report["completed"] is True
    assert report["clip_count"] == 2
    assert report["decisions"][0]["text"] == "peak"
    after = conn.execute("SELECT count(*) AS n FROM eval_reports").fetchone()
    assert before is not None and after is not None
    assert int(after["n"]) == int(before["n"])


def test_mcp_refuses_mutation_tool_names(conn: psycopg.Connection) -> None:
    for name in ("admit", "publish", "upload", "delete", "sync", "approve", "confirm", "execute"):
        with pytest.raises(InspectError):
            call_tool(conn, name, {})


def test_stdio_server_lists_and_calls_job_status(conn: psycopg.Connection) -> None:
    insert_job(conn, job_new("job-rpc-1", url_source("https://example.com/rpc.mp4")))
    payload = [
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {},
            }
        ),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "job.status",
                    "arguments": {"job_id": "job-rpc-1"},
                },
            }
        ),
    ]
    incoming = StringIO("\n".join(payload) + "\n")
    outgoing = StringIO()
    serve(incoming, outgoing, database_url=DATABASE_URL)
    replies = [json.loads(line) for line in outgoing.getvalue().splitlines() if line.strip()]
    assert replies[0]["id"] == 1
    names = {tool["name"] for tool in replies[1]["result"]["tools"]}
    assert names == {
        "ledger.search",
        "job.status",
        "job.search",
        "candidate.search",
        "decision.search",
        "shelf.list",
        "upload.history",
        "upload.search",
        "cost.search",
        "cost.summarize",
        "harness.report",
    }
    body = json.loads(replies[2]["result"]["content"][0]["text"])
    assert body["id"] == "job-rpc-1"
    assert body["status"] == "PENDING"
