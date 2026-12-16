"""QUERY seam. Route, then narrate. Keyword fallback when routing fails.

The model client is injected. This module does not import a transport.
"""

from __future__ import annotations

import html
import json
import logging
from dataclasses import dataclass
from typing import Callable

from ui.openclaw import (
    ALLOWED_MCP_TOOLS,
    FORBIDDEN_MCP_TOOLS,
    UnanswerableQueryError,
    enrich_inspect_records,
    format_inspect_html,
    route_question,
    unanswerable_html,
)

# Strict cap: a search routing call must not hang the bar.
DEFAULT_QUERY_TIMEOUT_SECONDS = 12.0
_MAX_TOKENS = 256
_NARRATE_MAX_TOKENS = 120
_TEMPERATURE = 0.0
_NOTHING_FOUND = "No matching records found."

_LOG = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "You route one operator question to a single read-only inspect tool. "
    'Reply with JSON only: {"tool": "<name>", "arguments": {}}. '
    f"Allowed tools: {', '.join(sorted(ALLOWED_MCP_TOOLS))}. "
    "Never propose publish, upload, delete, sync, approve, confirm, admit, or execute. "
    'If the question is not an inspect lookup, return {"tool": "", "arguments": {}}.'
)

_NARRATE_PROMPT = (
    "Answer the operator in 1-3 plain sentences grounded only in the records below. "
    "Do not invent job ids, costs, or statuses that are not in those records."
)


@dataclass(frozen=True)
class QueryResult:
    html: str
    tool_name: str | None
    fallback_used: bool


@dataclass(frozen=True)
class _NarrateOutcome:
    prose: str | None
    hard_fail: bool


QwenClient = Callable[..., str]
CallMcp = Callable[[str, dict[str, object] | None], object]


def execute_query(
    conn: object,
    question: str,
    *,
    qwen_client: QwenClient,
    call_mcp: CallMcp,
) -> QueryResult:
    """Route to one inspect tool, then narrate the records. Keyword route if routing fails."""
    del conn  # MCP is injected; the connection stays with the caller.
    routed = _route(question, qwen_client)
    if routed is None:
        return QueryResult(html=unanswerable_html(), tool_name=None, fallback_used=True)

    tool_name, arguments, route_fallback = routed
    records = call_mcp(tool_name, arguments)
    if _records_empty(records):
        return QueryResult(
            html=_nothing_found_html(),
            tool_name=tool_name,
            fallback_used=route_fallback,
        )

    narrated = _narrate(question, records, qwen_client)
    if narrated.prose is None:
        enriched = enrich_inspect_records(
            tool_name, arguments, records, call=call_mcp
        )
        # Soft fail (tool-shaped JSON instead of sentences): keep route_fallback.
        # Hard fail (timeout/empty): mark fallback_used so operators see the miss.
        used_fallback = True if narrated.hard_fail else route_fallback
        return QueryResult(
            html=format_inspect_html(tool_name, enriched),
            tool_name=tool_name,
            fallback_used=used_fallback,
        )
    return QueryResult(
        html=_prose_html(narrated.prose),
        tool_name=tool_name,
        fallback_used=route_fallback,
    )


def run_openclaw_query(
    conn: object,
    question: str,
    *,
    call_mcp: CallMcp,
    qwen_client: QwenClient | None = None,
) -> QueryResult:
    """Till QUERY entry. MCP call is injected — door must not import operator_mcp."""
    client = qwen_client if qwen_client is not None else _default_qwen_client()
    return execute_query(conn, question, qwen_client=client, call_mcp=call_mcp)


def _default_qwen_client() -> QwenClient:
    from local_qwen import default_client

    return default_client()


def _prompt(question: str) -> str:
    body = question if question is not None else ""
    return f"{_SYSTEM_PROMPT}\n\nOperator question:\n{body}"


def _narrate_prompt(question: str, records: object) -> str:
    body = question if question is not None else ""
    payload = json.dumps(_jsonable(records), default=str)
    return f"{_NARRATE_PROMPT}\n\nOperator question:\n{body}\n\nRecords:\n{payload}"


def _route(
    question: str,
    qwen_client: QwenClient,
) -> tuple[str, dict[str, object], bool] | None:
    try:
        reply = qwen_client(
            _prompt(question),
            enable_thinking=False,
            temperature=_TEMPERATURE,
            max_tokens=_MAX_TOKENS,
            timeout=DEFAULT_QUERY_TIMEOUT_SECONDS,
        )
    except (TimeoutError, ConnectionError, OSError, RuntimeError) as exc:
        return _keyword_route(question, reason=str(exc))

    if not isinstance(reply, str) or not reply.strip():
        return _keyword_route(question, reason="empty local reply")

    proposal = _parse_proposal(reply)
    if proposal is None:
        return _keyword_route(question, reason="malformed model output")

    tool_name, arguments = proposal
    if tool_name in FORBIDDEN_MCP_TOOLS or tool_name not in ALLOWED_MCP_TOOLS:
        return _keyword_route(question, reason="tool not on the read-only allowlist")
    return tool_name, arguments, False


def _keyword_route(
    question: str,
    *,
    reason: str,
) -> tuple[str, dict[str, object], bool] | None:
    _log_fallback(reason)
    try:
        tool_name, arguments = route_question(question)
    except (UnanswerableQueryError, ValueError):
        return None
    return tool_name, arguments, True


def _narrate(question: str, records: object, qwen_client: QwenClient) -> _NarrateOutcome:
    try:
        reply = qwen_client(
            _narrate_prompt(question, records),
            enable_thinking=False,
            temperature=_TEMPERATURE,
            max_tokens=_NARRATE_MAX_TOKENS,
            timeout=DEFAULT_QUERY_TIMEOUT_SECONDS,
        )
    except (TimeoutError, ConnectionError, OSError, RuntimeError) as exc:
        _log_prose_fallback(str(exc))
        return _NarrateOutcome(prose=None, hard_fail=True)
    if not isinstance(reply, str) or not reply.strip():
        _log_prose_fallback("empty narrate reply")
        return _NarrateOutcome(prose=None, hard_fail=True)
    # Narrate must be sentences, not another tool-routing JSON blob.
    if _parse_proposal(reply) is not None:
        _log_prose_fallback("narrate returned tool-shaped json")
        return _NarrateOutcome(prose=None, hard_fail=False)
    return _NarrateOutcome(prose=reply, hard_fail=False)


def _records_empty(records: object) -> bool:
    if records is None:
        return True
    if isinstance(records, dict):
        return len(records) == 0
    if isinstance(records, (str, bytes, bytearray)):
        return False
    if isinstance(records, (list, tuple, set, frozenset)):
        return len(records) == 0
    return False


def _nothing_found_html() -> str:
    return f"<p>{html.escape(_NOTHING_FOUND, quote=True)}</p>"


def _prose_html(prose: str) -> str:
    return f'<p class="prose">{html.escape(prose, quote=True)}</p>'


def _jsonable(value: object) -> object:
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return value


def _log_fallback(reason: str) -> None:
    _LOG.info("openclaw query fallback_used: true (%s)", reason)


def _log_prose_fallback(reason: str) -> None:
    _LOG.info("openclaw query prose_fallback: true fallback_used: true (%s)", reason)


def _parse_proposal(raw: str) -> tuple[str, dict[str, object]] | None:
    text = _strip_fence(raw.strip())
    if not text:
        return None
    data = _load_object(text)
    if not isinstance(data, dict):
        return None
    tool = data.get("tool")
    arguments = data.get("arguments")
    if not isinstance(tool, str) or not tool.strip():
        return None
    if not isinstance(arguments, dict):
        return None
    return tool, arguments


def _strip_fence(text: str) -> str:
    if not text.startswith("```"):
        return text
    lines = text.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _load_object(text: str) -> object | None:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None
