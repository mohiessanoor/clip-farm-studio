"""Red tests for CR-004: OpenClaw QUERY natural-language prose answers.

Bindings:
- FR-OPENCLAW-SEARCH-01: two-step route -> MCP -> narrate; primary UI is
  escaped prose grounded in MCP records, not inspect <pre>.
- FR-OPENCLAW-SEARCH-02: prose HTML-escaped before render (no XSS); malformed
  or timed-out narrate does not refuse when records exist.
- FR-OPENCLAW-SEARCH-03: narrate prompt includes operator question + MCP
  inspect payload for grounded prose (no invented job ids/costs/statuses).
- FR-OPENCLAW-SEARCH-04: empty MCP result set returns deterministic
  "No matching records found." prose and skips the second Qwen call.
- FR-OPENCLAW-SEARCH-05: both route and narrate Qwen calls enforce
  enable_thinking=False, tight max_tokens (route <= 256, narrate <= 120),
  and per-call timeout <= 12s.
- INV-OPENCLAW-PROSE-FALLBACK-01: narrate timeout/error/empty after MCP
  returned non-empty records falls back to format_inspect_html and logs
  prose_fallback: true; never replaces with UNANSWERABLE_QUERY.
- INV-OPENCLAW-REFUSAL-SCOPE-01: UNANSWERABLE_QUERY is only returned when no
  inspect tool ran.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from ui.openclaw import UNANSWERABLE_QUERY


def _search_policy() -> Any:
    from door import search_policy

    return search_policy


def _reply_json(payload: dict[str, object]) -> str:
    return json.dumps(payload)


# ---------------------------------------------------------------------------
# FR-OPENCLAW-SEARCH-01 & FR-OPENCLAW-SEARCH-03: Grounded Prose (cost / eval)
# ---------------------------------------------------------------------------


def test_fr_openclaw_search_01_cost_query_returns_grounded_prose_not_inspect_pre() -> None:
    """FR-OPENCLAW-SEARCH-01 / FR-OPENCLAW-SEARCH-03: cost query routes to
    cost.summarize, passes question + MCP payload to narrate, and renders
    escaped prose instead of primary inspect <pre>."""
    captured: list[dict[str, Any]] = []

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        captured.append(
            {
                "prompt": prompt,
                "enable_thinking": enable_thinking,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": timeout,
            }
        )
        if len(captured) == 1:
            return _reply_json(
                {"tool": "cost.summarize", "arguments": {"group_by": "model"}}
            )
        return "universal-2 was the top model at $0.04 across 3 calls with 1 failure."

    def fake_mcp(name: str, arguments: dict[str, object] | None) -> object:
        assert name == "cost.summarize"
        return (
            {
                "model": "universal-2",
                "estimated_usd": 0.04,
                "calls": 3,
                "failures": 1,
            },
        )

    question = "which model cost us the most today?"
    result = _search_policy().execute_query(
        object(),
        question,
        qwen_client=fake_qwen,
        call_mcp=fake_mcp,
    )

    assert len(captured) == 2
    narrate_prompt = captured[1]["prompt"]
    assert question in narrate_prompt
    assert "universal-2" in narrate_prompt
    assert "0.04" in narrate_prompt

    assert result.tool_name == "cost.summarize"
    assert result.fallback_used is False
    assert (
        "universal-2 was the top model at $0.04 across 3 calls with 1 failure."
        in result.html
    )
    assert '<pre class="inspect">' not in result.html
    assert "inspect-tool" not in result.html
    assert UNANSWERABLE_QUERY not in result.html


def test_fr_openclaw_search_03_eval_query_narrate_prompt_grounds_on_question_and_records() -> None:
    """FR-OPENCLAW-SEARCH-03: eval/harness query passes operator question and
    MCP records into narrate prompt and renders grounded prose."""
    captured: list[dict[str, Any]] = []

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        captured.append(
            {
                "prompt": prompt,
                "enable_thinking": enable_thinking,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": timeout,
            }
        )
        if len(captured) == 1:
            return _reply_json({"tool": "harness.report", "arguments": {}})
        return "Fixture cooked-ok completed with 2 clips."

    def fake_mcp(name: str, arguments: dict[str, object] | None) -> object:
        assert name == "harness.report"
        return ({"fixture_id": "cooked-ok", "completed": True, "clip_count": 2},)

    question = "how did the latest eval harness run go?"
    result = _search_policy().execute_query(
        object(),
        question,
        qwen_client=fake_qwen,
        call_mcp=fake_mcp,
    )

    assert len(captured) == 2
    narrate_prompt = captured[1]["prompt"]
    assert question in narrate_prompt
    assert "cooked-ok" in narrate_prompt
    assert "clip_count" in narrate_prompt

    assert result.tool_name == "harness.report"
    assert result.fallback_used is False
    assert "Fixture cooked-ok completed with 2 clips." in result.html
    assert '<pre class="inspect">' not in result.html
    assert "inspect-tool" not in result.html


# ---------------------------------------------------------------------------
# FR-OPENCLAW-SEARCH-04: Empty MCP Set Short-Circuit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("empty_records", [(), [], {}])
def test_fr_openclaw_search_04_empty_mcp_records_returns_nothing_found_and_skips_narrate(
    empty_records: object,
) -> None:
    """FR-OPENCLAW-SEARCH-04: empty MCP result set returns deterministic
    'No matching records found.' prose and never invokes narrate."""
    qwen_calls = 0

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        nonlocal qwen_calls
        qwen_calls += 1
        if qwen_calls == 1:
            return _reply_json(
                {
                    "tool": "job.search",
                    "arguments": {"needle": "", "status": "COMPLETED"},
                }
            )
        pytest.fail("narrate Qwen call must be skipped when MCP returns empty records")

    result = _search_policy().execute_query(
        object(),
        "show completed jobs",
        qwen_client=fake_qwen,
        call_mcp=lambda _n, _a: empty_records,
    )

    assert qwen_calls == 1
    assert result.tool_name == "job.search"
    assert result.fallback_used is False
    assert "No matching records found." in result.html
    assert UNANSWERABLE_QUERY not in result.html
    assert '<pre class="inspect">' not in result.html


def test_fr_openclaw_search_04_keyword_fallback_empty_mcp_returns_nothing_found_without_narrate() -> None:
    """FR-OPENCLAW-SEARCH-04: even after keyword fallback, empty MCP records
    short-circuit to 'No matching records found.' without calling narrate."""
    qwen_calls = 0

    def failing_route_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        nonlocal qwen_calls
        qwen_calls += 1
        if qwen_calls == 1:
            raise TimeoutError("route timed out")
        pytest.fail("narrate Qwen call must be skipped when MCP returns empty records")

    result = _search_policy().execute_query(
        object(),
        "completed jobs",
        qwen_client=failing_route_qwen,
        call_mcp=lambda _n, _a: (),
    )

    assert qwen_calls == 1
    assert result.tool_name == "job.search"
    assert result.fallback_used is True
    assert "No matching records found." in result.html
    assert UNANSWERABLE_QUERY not in result.html
    assert '<pre class="inspect">' not in result.html


# ---------------------------------------------------------------------------
# FR-OPENCLAW-SEARCH-05: Inference Bounds on Both Calls
# ---------------------------------------------------------------------------


def test_fr_openclaw_search_05_both_route_and_narrate_enforce_thinking_off_and_tight_bounds() -> None:
    """FR-OPENCLAW-SEARCH-05: both route and narrate calls pass
    enable_thinking=False, tight max_tokens (route <= 256, narrate <= 120),
    and per-call timeout <= 12s."""
    captured: list[dict[str, Any]] = []

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        captured.append(
            {
                "prompt": prompt,
                "enable_thinking": enable_thinking,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": timeout,
            }
        )
        if len(captured) == 1:
            return _reply_json({"tool": "shelf.list", "arguments": {}})
        return "One clip is waiting on the shelf."

    result = _search_policy().execute_query(
        object(),
        "what is on the shelf?",
        qwen_client=fake_qwen,
        call_mcp=lambda _n, _a: ({"job_id": "job-shelf-1", "status": "READY"},),
    )

    assert result.fallback_used is False
    assert len(captured) == 2

    route_call, narrate_call = captured
    assert route_call["enable_thinking"] is False
    assert isinstance(route_call["max_tokens"], int) and 0 < route_call["max_tokens"] <= 256
    assert isinstance(route_call["timeout"], (int, float)) and 0 < route_call["timeout"] <= 12

    assert narrate_call["enable_thinking"] is False
    assert isinstance(narrate_call["max_tokens"], int) and 0 < narrate_call["max_tokens"] <= 120
    assert isinstance(narrate_call["timeout"], (int, float)) and 0 < narrate_call["timeout"] <= 12

    assert (
        isinstance(_search_policy().DEFAULT_QUERY_TIMEOUT_SECONDS, (int, float))
        and 0 < _search_policy().DEFAULT_QUERY_TIMEOUT_SECONDS <= 12
    )


# ---------------------------------------------------------------------------
# INV-OPENCLAW-PROSE-FALLBACK-01: Narrate Failure -> Inspect HTML (Not Refusal)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("narrate timed out"),
        ConnectionError("local qwen unreachable during narrate"),
        OSError("connection reset during narrate"),
        RuntimeError("local qwen failed during narrate"),
    ],
)
def test_inv_openclaw_prose_fallback_01_narrate_error_falls_back_to_inspect_html_and_logs(
    exc: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """INV-OPENCLAW-PROSE-FALLBACK-01: when narrate raises after MCP returned
    non-empty records, fall back to format_inspect_html (never UNANSWERABLE_QUERY)
    and log prose_fallback."""
    qwen_calls = 0

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        nonlocal qwen_calls
        qwen_calls += 1
        if qwen_calls == 1:
            return _reply_json(
                {
                    "tool": "ledger.search",
                    "arguments": {"needle": "", "kind": "jobs", "status": "FAILED"},
                }
            )
        raise exc

    with caplog.at_level(logging.INFO):
        result = _search_policy().execute_query(
            object(),
            "anything broken lately?",
            qwen_client=fake_qwen,
            call_mcp=lambda _n, _a: (
                {"id": "job-prose-fb-1", "status": "FAILED", "error": "mux failed"},
            ),
        )

    assert qwen_calls == 2
    assert result.tool_name == "ledger.search"
    assert result.fallback_used is True
    assert '<pre class="inspect">' in result.html
    assert "ledger.search" in result.html
    assert "job-prose-fb-1" in result.html
    assert "mux failed" in result.html
    assert UNANSWERABLE_QUERY not in result.html
    assert any(
        getattr(rec, "prose_fallback", False) is True
        or "prose_fallback" in rec.getMessage()
        for rec in caplog.records
    ), "prose fallback must log prose_fallback: true"


@pytest.mark.parametrize("empty_reply", ["", "   \n\t  "])
def test_inv_openclaw_prose_fallback_01_empty_narrate_reply_falls_back_to_inspect_html(
    empty_reply: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """INV-OPENCLAW-PROSE-FALLBACK-01: empty/whitespace narrate reply after
    non-empty MCP records falls back to inspect HTML and logs prose_fallback."""
    qwen_calls = 0

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        nonlocal qwen_calls
        qwen_calls += 1
        if qwen_calls == 1:
            return _reply_json({"tool": "cost.search", "arguments": {}})
        return empty_reply

    with caplog.at_level(logging.INFO):
        result = _search_policy().execute_query(
            object(),
            "show recent model spend",
            qwen_client=fake_qwen,
            call_mcp=lambda _n, _a: (
                {"model": "gemini-2.5-flash", "estimated_usd": 0.01},
            ),
        )

    assert qwen_calls == 2
    assert result.tool_name == "cost.search"
    assert result.fallback_used is True
    assert '<pre class="inspect">' in result.html
    assert "cost.search" in result.html
    assert "gemini-2.5-flash" in result.html
    assert UNANSWERABLE_QUERY not in result.html
    assert any(
        getattr(rec, "prose_fallback", False) is True
        or "prose_fallback" in rec.getMessage()
        for rec in caplog.records
    ), "prose fallback must log prose_fallback: true"


# ---------------------------------------------------------------------------
# FR-OPENCLAW-SEARCH-02: XSS in Narrated Prose Escaped
# ---------------------------------------------------------------------------


def test_fr_openclaw_search_02_xss_in_narrate_prose_is_escaped() -> None:
    """FR-OPENCLAW-SEARCH-02: raw HTML/script tags emitted by the narrate step
    are HTML-escaped before returning to the UI."""
    qwen_calls = 0

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        nonlocal qwen_calls
        qwen_calls += 1
        if qwen_calls == 1:
            return _reply_json({"tool": "job.search", "arguments": {"needle": ""}})
        return 'Job job-safe-1 done <script>alert("xss")</script><img src=x onerror=alert(1)>'

    result = _search_policy().execute_query(
        object(),
        "list completed jobs",
        qwen_client=fake_qwen,
        call_mcp=lambda _n, _a: ({"id": "job-safe-1", "status": "COMPLETED"},),
    )

    assert qwen_calls == 2
    assert result.tool_name == "job.search"
    assert result.fallback_used is False
    assert '<pre class="inspect">' not in result.html
    assert "job-safe-1" in result.html
    assert "<script>" not in result.html
    assert "<img " not in result.html
    assert "&lt;script&gt;" in result.html
    assert "&lt;img " in result.html


# ---------------------------------------------------------------------------
# INV-OPENCLAW-REFUSAL-SCOPE-01: Refusal Only When No Tool Ran
# ---------------------------------------------------------------------------


def test_inv_openclaw_refusal_scope_01_unroutable_query_refuses_without_mcp_or_narrate() -> None:
    """INV-OPENCLAW-REFUSAL-SCOPE-01: when neither local Qwen nor keyword
    routing can map the question to an inspect tool, return UNANSWERABLE_QUERY
    without calling MCP or narrate."""
    qwen_calls = 0
    mcp_calls: list[tuple[str, dict[str, object] | None]] = []

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        nonlocal qwen_calls
        qwen_calls += 1
        return _reply_json({"tool": "", "arguments": {}})

    def spy_mcp(name: str, arguments: dict[str, object] | None) -> object:
        mcp_calls.append((name, arguments))
        return ()

    result = _search_policy().execute_query(
        object(),
        "what is the meaning of life?",
        qwen_client=fake_qwen,
        call_mcp=spy_mcp,
    )

    assert qwen_calls == 1
    assert mcp_calls == []
    assert result.tool_name is None
    assert result.fallback_used is True
    assert UNANSWERABLE_QUERY in result.html
    assert "No matching records found." not in result.html
