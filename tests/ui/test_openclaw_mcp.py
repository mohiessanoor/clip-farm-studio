"""OpenClaw may consult MCP for questions. It may not mutate through MCP."""

import pytest

from ui import openclaw
from ui.openclaw import route_question


def test_openclaw_consults_allowed_inspect_tools_only() -> None:
    seen: list[tuple[str, object]] = []

    def fake_call(name: str, arguments: object) -> str:
        seen.append((name, arguments))
        return "ok"

    result = openclaw.consult_mcp(
        "job.status", {"job_id": "job-1"}, call=fake_call
    )
    assert result == "ok"
    assert seen == [("job.status", {"job_id": "job-1"})]


@pytest.mark.parametrize(
    "name",
    ["publish", "upload", "delete", "sync", "approve", "confirm", "admit", "execute"],
)
def test_openclaw_refuses_mcp_mutations(name: str) -> None:
    called = False

    def fake_call(_name: str, _arguments: object) -> str:
        nonlocal called
        called = True
        return "no"

    with pytest.raises(PermissionError):
        openclaw.consult_mcp(name, {}, call=fake_call)
    assert called is False


@pytest.mark.parametrize(
    ("question", "tool", "expect"),
    [
        (
            "Which jobs failed today?",
            "ledger.search",
            {"kind": "jobs", "status": "FAILED"},
        ),
        (
            "return the jobs succeeded today",
            "job.search",
            {"needle": "", "status": "COMPLETED"},
        ),
        (
            "completed jobs",
            "job.search",
            {"needle": "", "status": "COMPLETED"},
        ),
        (
            "What is job-abc doing right now?",
            "job.status",
            {"job_id": "job-abc"},
        ),
        (
            "job-search-fail",
            "job.status",
            {"job_id": "job-search-fail"},
        ),
        (
            "job-search-ok",
            "job.status",
            {"job_id": "job-search-ok"},
        ),
        (
            "2b7089967ffc4ebab0d13ae19c89d886",
            "job.status",
            {"job_id": "2b7089967ffc4ebab0d13ae19c89d886"},
        ),
        (
            "Why was this clip rejected?",
            "decision.search",
            {"needle": ""},
        ),
        (
            "reason",
            "decision.search",
            {"needle": ""},
        ),
        (
            "reason for completed jobs",
            "decision.search",
            {"needle": ""},
        ),
        (
            "why were completed jobs kept",
            "decision.search",
            {"needle": ""},
        ),
        (
            "find creator shorud",
            "candidate.search",
            {"creator": "shorud"},
        ),
        (
            "show uploads mentioning timeout",
            "upload.search",
            {"needle": "timeout"},
        ),
        (
            "search rejected clips containing tournament finals",
            "decision.search",
            {"needle": "tournament finals"},
        ),
        (
            "find candidate world championships",
            "candidate.search",
            {"needle": "world championships"},
        ),
        (
            "Show today's publish queue.",
            "shelf.list",
            {},
        ),
        (
            "List uploads that failed in the last 24 hours.",
            "upload.history",
            {"status": "failed", "hours": 24},
        ),
        (
            "which model failed the most",
            "cost.summarize",
            {"group_by": "model"},
        ),
        (
            "which model did the most",
            "cost.summarize",
            {"group_by": "model"},
        ),
        (
            "show cost for job-abc",
            "cost.search",
            {"job_id": "job-abc"},
        ),
        (
            "eval harness",
            "harness.report",
            {},
        ),
        (
            "show eval output",
            "harness.report",
            {},
        ),
        (
            "eval harness cooked-ok",
            "harness.report",
            {"needle": "cooked-ok"},
        ),
        (
            "report",
            "harness.report",
            {},
        ),
        (
            "reports",
            "harness.report",
            {},
        ),
        (
            "show reports cooked-ok",
            "harness.report",
            {"needle": "cooked-ok"},
        ),
        (
            "show cost for harness fixture",
            "cost.search",
            {},
        ),
        (
            "Find candidates from creator X.",
            "candidate.search",
            {"creator": "X"},
        ),
        (
            "Show shelf carry items older than two nights.",
            "shelf.list",
            {"carry_older_than_hours": 48},
        ),
    ],
)
def test_route_question_maps_operator_prompts_to_inspect_tools(
    question: str, tool: str, expect: dict[str, object]
) -> None:
    name, arguments = route_question(question)
    assert name == tool
    assert name in openclaw.ALLOWED_MCP_TOOLS
    assert name not in openclaw.FORBIDDEN_MCP_TOOLS
    for key, value in expect.items():
        assert arguments[key] == value


def test_route_question_does_not_name_mutation_tools() -> None:
    for question in (
        "publish the clip",
        "upload now",
        "admit this url",
        "sync to vps",
    ):
        with pytest.raises(openclaw.UnanswerableQueryError):
            route_question(question)


def test_format_inspect_html_makes_job_ids_copyable() -> None:
    fragment = openclaw.format_inspect_html(
        "job.search",
        ({"id": "job-search-ok", "status": "COMPLETED"},),
    )
    assert "job.search" in fragment
    assert 'class="copy-id"' in fragment
    assert 'data-copy="job-search-ok"' in fragment
    assert "&lt;script&gt;" not in fragment


def test_unroutable_or_illegal_question_is_refused_in_one_sentence() -> None:
    fragment = openclaw.handle_question(object(), "how many vibes today")
    assert openclaw.UNANSWERABLE_QUERY in fragment
    assert "ledger.search" not in fragment

    # CR-001: when a backend proposer proposes a forbidden tool, OpenClaw still
    # refuses in one sentence without executing any MCP mutation.
    refused = openclaw.handle_question(
        object(),
        "delete everything",
        propose_tool=lambda _q: ("delete", {}),
    )
    assert openclaw.UNANSWERABLE_QUERY in refused
    assert "delete" not in refused


def test_question_can_read_through_mcp_consult_without_writes() -> None:
    writes: list[str] = []

    def inspect_reader(question: str) -> str:
        return str(
            openclaw.consult_mcp(
                "ledger.search",
                {"needle": question, "kind": "jobs"},
                call=lambda name, arguments: f"{name}:{arguments}",
            )
        )

    fragment = openclaw.answer_question(
        "Which jobs failed today?", ledger_reader=inspect_reader
    )
    assert "ledger.search" in fragment
    assert writes == []
