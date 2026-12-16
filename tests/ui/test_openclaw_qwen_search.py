"""Red tests for CR-003: Local laptop Qwen-powered OpenClaw search bar.

Bindings:
- FR-OPENCLAW-SEARCH-01: backend QUERY seam calls injected local Qwen client
  (not OpenRouter, not aigateway) with strict timeout and max-token cap;
  resolves NL to inspect MCP allowlist.
- FR-OPENCLAW-SEARCH-02: model/tool output sanitized before HTML render;
  malformed output falls back cleanly; no raw HTML/XSS from model or tool text.
- INV-OPENCLAW-SEARCH-FALLBACK-01: timeout / connection / empty local reply
  never hangs or crashes; falls back to keyword route_question or deterministic
  refusal; logs fallback_used: true.
- INV-OPENCLAW-SEARCH-BOUNDARY: QUERY uses local Qwen only; no OPENROUTER key
  required and no aigateway dependency.
- Read-Only Operator Boundary: Qwen/MCP path cannot invoke forbidden tools
  (publish/upload/delete/sync/approve/confirm/admit/execute) or unknown tools.
- Intent Doors Frozen: resolve_operator_intent remains keyword-only
  (LINK/FILE/WATCH/QUERY); model does not invent a fifth door.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import pytest

from ui import openclaw
from ui.openclaw import (
    ALLOWED_MCP_TOOLS,
    FORBIDDEN_MCP_TOOLS,
    UNANSWERABLE_QUERY,
    Intent,
    resolve_operator_intent,
)


def _search_policy() -> Any:
    from door import search_policy

    return search_policy


def _reply_json(payload: dict[str, object]) -> str:
    return json.dumps(payload)


# ---------------------------------------------------------------------------
# FR-OPENCLAW-SEARCH-01: Qwen Query Handling via injected local Qwen client
# ---------------------------------------------------------------------------


def test_fr_openclaw_search_01_qwen_resolves_nl_query_via_local_qwen_with_bounds() -> None:
    """FR-OPENCLAW-SEARCH-01 / FR-OPENCLAW-SEARCH-05: NL query that keywords
    miss runs two-step local Qwen (route -> MCP -> narrate) with tight bounds,
    returning grounded prose rather than primary inspect <pre>."""
    captured_calls: list[dict[str, Any]] = []
    mcp_calls: list[tuple[str, dict[str, object] | None]] = []

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        captured_calls.append(
            {
                "prompt": prompt,
                "enable_thinking": enable_thinking,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": timeout,
            }
        )
        if len(captured_calls) == 1:
            return _reply_json(
                {
                    "tool": "ledger.search",
                    "arguments": {"needle": "", "kind": "jobs", "status": "FAILED"},
                }
            )
        return "Job job-qwen-1 failed during alignment with error align failed."

    def fake_mcp(name: str, arguments: dict[str, object] | None) -> object:
        mcp_calls.append((name, arguments))
        return ({"id": "job-qwen-1", "status": "FAILED", "error": "align failed"},)

    # Natural-language phrasing that local keyword routes do not match.
    question = "anything broken in the studio lately?"
    with pytest.raises(openclaw.UnanswerableQueryError):
        openclaw.route_question(question)

    result = _search_policy().execute_query(
        object(),
        question,
        qwen_client=fake_qwen,
        call_mcp=fake_mcp,
    )

    assert len(captured_calls) == 2
    route_call, narrate_call = captured_calls

    assert question in route_call["prompt"]
    assert route_call["enable_thinking"] is False
    assert isinstance(route_call["temperature"], (int, float)) and 0.0 <= route_call["temperature"] <= 0.3
    assert isinstance(route_call["max_tokens"], int) and 0 < route_call["max_tokens"] <= 256
    assert isinstance(route_call["timeout"], (int, float)) and 0 < route_call["timeout"] <= 12

    assert question in narrate_call["prompt"]
    assert "job-qwen-1" in narrate_call["prompt"]
    assert "align failed" in narrate_call["prompt"]
    assert narrate_call["enable_thinking"] is False
    assert isinstance(narrate_call["max_tokens"], int) and 0 < narrate_call["max_tokens"] <= 120
    assert isinstance(narrate_call["timeout"], (int, float)) and 0 < narrate_call["timeout"] <= 12

    assert (
        isinstance(_search_policy().DEFAULT_QUERY_TIMEOUT_SECONDS, (int, float))
        and 0 < _search_policy().DEFAULT_QUERY_TIMEOUT_SECONDS <= 12
    )

    assert mcp_calls == [
        ("ledger.search", {"needle": "", "kind": "jobs", "status": "FAILED"})
    ]
    assert result.tool_name == "ledger.search"
    assert result.fallback_used is False
    assert "Job job-qwen-1 failed during alignment with error align failed." in result.html
    assert '<pre class="inspect">' not in result.html
    assert "inspect-tool" not in result.html


def test_inv_openclaw_search_boundary_query_requires_no_openrouter_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """INV-OPENCLAW-SEARCH-BOUNDARY: local Qwen QUERY works with no OPENROUTER
    key in the environment and no credentials argument."""
    monkeypatch.delenv("OPENROUTER", raising=False)

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        return _reply_json(
            {
                "tool": "ledger.search",
                "arguments": {"needle": "", "kind": "jobs", "status": "FAILED"},
            }
        )

    result = _search_policy().execute_query(
        object(),
        "anything broken in the studio lately?",
        qwen_client=fake_qwen,
        call_mcp=lambda _n, _a: ({"id": "job-local-1", "status": "FAILED"},),
    )

    assert result.fallback_used is False
    assert result.tool_name == "ledger.search"
    assert "job-local-1" in result.html


def test_fr_openclaw_search_01_intent_doors_remain_closed_four_intents() -> None:
    """FR-OPENCLAW-SEARCH-01 / Frozen Intent Law: resolve_operator_intent stays
    keyword-based across LINK/FILE/WATCH/QUERY; no fifth intent exists."""
    assert {intent.value for intent in Intent} == {"link", "file", "watch", "query"}
    assert resolve_operator_intent("https://example.com/v.mp4").intent is Intent.LINK
    assert resolve_operator_intent("watch job-abc").intent is Intent.WATCH
    assert resolve_operator_intent("anything broken lately?").intent is Intent.QUERY


# ---------------------------------------------------------------------------
# FR-OPENCLAW-SEARCH-02: Response Sanitization & Grounding
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "malformed_text",
    [
        "Sure! Here is a free-form prose answer without JSON.",
        "",
        "   ",
        "{not valid json",
        '["ledger.search", {}]',
        json.dumps({"tool": 123, "arguments": {}}),
        json.dumps({"tool": "ledger.search", "arguments": "not-a-dict"}),
        json.dumps({"arguments": {"needle": "x"}}),
        "<script>alert('xss')</script>",
    ],
)
def test_fr_openclaw_search_02_malformed_model_output_triggers_structured_fallback(
    malformed_text: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """FR-OPENCLAW-SEARCH-02 / INV-OPENCLAW-REFUSAL-SCOPE-01: malformed route
    output on an unroutable question never runs MCP or narrate, never renders
    raw model prose or HTML as authority, and refuses cleanly."""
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
        return malformed_text

    def fake_mcp(name: str, arguments: dict[str, object] | None) -> object:
        mcp_calls.append((name, arguments))
        return ()

    with caplog.at_level(logging.INFO):
        result = _search_policy().execute_query(
            object(),
            "how many vibes today",
            qwen_client=fake_qwen,
            call_mcp=fake_mcp,
        )

    assert qwen_calls == 1
    assert mcp_calls == []
    assert result.tool_name is None
    assert result.fallback_used is True
    assert UNANSWERABLE_QUERY in result.html
    assert "<script>" not in result.html
    assert "free-form prose" not in result.html


def test_fr_openclaw_search_02_xss_in_model_or_tool_output_is_escaped() -> None:
    """FR-OPENCLAW-SEARCH-02: HTML/XSS payloads in model arguments, MCP records,
    or narrated prose are escaped before rendering to the UI."""
    xss = '<img src=x onerror="alert(1)"><script>evil()</script>'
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
                    "tool": "decision.search",
                    "arguments": {"needle": xss},
                }
            )
        return f"Job job-xss-1 was dropped because {xss}"

    def fake_mcp(name: str, arguments: dict[str, object] | None) -> object:
        if name == "decision.search":
            return ({"job_id": "job-xss-1", "reason": xss},)
        return ()

    result = _search_policy().execute_query(
        object(),
        "why did that weird clip get dropped?",
        qwen_client=fake_qwen,
        call_mcp=fake_mcp,
    )

    assert qwen_calls == 2
    assert result.tool_name == "decision.search"
    assert '<pre class="inspect">' not in result.html
    assert "job-xss-1" in result.html
    assert "<script>" not in result.html
    assert "<img " not in result.html
    assert "&lt;script&gt;" in result.html
    assert "&lt;img " in result.html


# ---------------------------------------------------------------------------
# INV-OPENCLAW-SEARCH-FALLBACK-01: Fail-Open / Non-Blocking UI
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("local qwen request timed out"),
        ConnectionError("local qwen endpoint unreachable"),
        OSError("local qwen connection reset by peer"),
        RuntimeError("unexpected local qwen failure"),
    ],
)
def test_inv_openclaw_search_fallback_01_falls_back_to_keyword_route_and_logs(
    exc: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """INV-OPENCLAW-SEARCH-FALLBACK-01: timeout, connection, or transport error
    must not hang or crash; keyword-routable questions fall back to
    route_question and log fallback_used: true."""
    mcp_calls: list[tuple[str, dict[str, object] | None]] = []

    def failing_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        raise exc

    def fake_mcp(name: str, arguments: dict[str, object] | None) -> object:
        mcp_calls.append((name, arguments))
        return ({"id": "job-fallback-1", "status": "FAILED"},)

    with caplog.at_level(logging.INFO):
        result = _search_policy().execute_query(
            object(),
            "Which jobs failed today?",
            qwen_client=failing_qwen,
            call_mcp=fake_mcp,
        )

    assert result.fallback_used is True
    assert result.tool_name == "ledger.search"
    assert mcp_calls == [
        ("ledger.search", {"needle": "", "kind": "jobs", "status": "FAILED"})
    ]
    assert "job-fallback-1" in result.html
    assert '<pre class="inspect">' in result.html
    assert UNANSWERABLE_QUERY not in result.html
    assert any(
        getattr(rec, "fallback_used", False) is True
        or "fallback_used" in rec.getMessage()
        for rec in caplog.records
    ), "fallback must log fallback_used: true"


@pytest.mark.parametrize("empty_reply", ["", "   \n\t  "])
def test_inv_openclaw_search_fallback_01_empty_local_reply_falls_back_to_keyword_route_and_logs(
    empty_reply: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """INV-OPENCLAW-SEARCH-FALLBACK-01: empty/whitespace local Qwen reply must
    fall back to keyword route_question for routable questions and log
    fallback_used: true."""
    mcp_calls: list[tuple[str, dict[str, object] | None]] = []

    def empty_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        return empty_reply

    def fake_mcp(name: str, arguments: dict[str, object] | None) -> object:
        mcp_calls.append((name, arguments))
        return ({"id": "job-empty-fallback-1", "status": "FAILED"},)

    with caplog.at_level(logging.INFO):
        result = _search_policy().execute_query(
            object(),
            "Which jobs failed today?",
            qwen_client=empty_qwen,
            call_mcp=fake_mcp,
        )

    assert result.fallback_used is True
    assert result.tool_name == "ledger.search"
    assert mcp_calls == [
        ("ledger.search", {"needle": "", "kind": "jobs", "status": "FAILED"})
    ]
    assert "job-empty-fallback-1" in result.html
    assert '<pre class="inspect">' in result.html
    assert UNANSWERABLE_QUERY not in result.html
    assert any(
        getattr(rec, "fallback_used", False) is True
        or "fallback_used" in rec.getMessage()
        for rec in caplog.records
    ), "fallback must log fallback_used: true"


@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("local qwen request timed out"),
        ConnectionError("local qwen endpoint unreachable"),
        RuntimeError("local qwen process crashed"),
    ],
)
def test_inv_openclaw_search_fallback_01_unroutable_error_returns_deterministic_refusal(
    exc: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """INV-OPENCLAW-SEARCH-FALLBACK-01: when local Qwen fails AND local keyword
    routing misses, return deterministic refusal HTML without crashing and log
    fallback_used."""
    def failing_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        raise exc

    with caplog.at_level(logging.INFO):
        result = _search_policy().execute_query(
            object(),
            "how many vibes today",
            qwen_client=failing_qwen,
            call_mcp=lambda _n, _a: pytest.fail("MCP must not be called on refusal"),
        )

    assert result.fallback_used is True
    assert result.tool_name is None
    assert UNANSWERABLE_QUERY in result.html
    assert any(
        getattr(rec, "fallback_used", False) is True
        or "fallback_used" in rec.getMessage()
        for rec in caplog.records
    ), "fallback must log fallback_used: true"


# ---------------------------------------------------------------------------
# Read-Only Operator Boundary: Forbidden & Unknown MCP Tools
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "forbidden_tool",
    sorted(FORBIDDEN_MCP_TOOLS) + ["db.drop", "shell.exec", "rail.enqueue", ""],
)
def test_read_only_qwen_cannot_invoke_forbidden_or_unknown_mcp_tools(
    forbidden_tool: str,
) -> None:
    """Read-Only Boundary: if local Qwen proposes a forbidden mutation tool or
    any non-allowlisted tool, MCP is never called, narrate is not called, and
    the query is refused."""
    qwen_calls = 0
    called: list[tuple[str, dict[str, object] | None]] = []

    def malicious_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        nonlocal qwen_calls
        qwen_calls += 1
        return _reply_json({"tool": forbidden_tool, "arguments": {"target": "all"}})

    def spy_mcp(name: str, arguments: dict[str, object] | None) -> object:
        called.append((name, arguments))
        return "SHOULD NEVER RUN"

    assert forbidden_tool not in ALLOWED_MCP_TOOLS
    result = _search_policy().execute_query(
        object(),
        "go ahead and ship everything right now",
        qwen_client=malicious_qwen,
        call_mcp=spy_mcp,
    )

    assert qwen_calls == 1
    assert called == [], f"forbidden/unknown tool {forbidden_tool!r} must never invoke MCP"
    assert result.tool_name is None
    assert UNANSWERABLE_QUERY in result.html
    assert "SHOULD NEVER RUN" not in result.html
