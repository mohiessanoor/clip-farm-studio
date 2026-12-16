"""OpenClaw: closed-intent classifier, confirm gates, ledger questions, watch, file grant."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Callable, Protocol
from urllib.parse import unquote, urlparse, urlsplit

_JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_WATCH_BARE = re.compile(r"^(?:watch|follow)\s*$", flags=re.IGNORECASE)
_WATCH_LINE = re.compile(
    r"^(?:watch|follow)\s+(?:job\s+)?(?P<id>[A-Za-z0-9][A-Za-z0-9._-]*)\s*$",
    flags=re.IGNORECASE,
)
_JOB_LINE = re.compile(
    r"^job\s+(?P<id>[A-Za-z0-9][A-Za-z0-9._-]*)\s*$",
    flags=re.IGNORECASE,
)
_WIN_PATH = re.compile(r"^[A-Za-z]:[\\/]")
class Intent(str, Enum):
    LINK = "link"
    FILE = "file"
    WATCH = "watch"
    QUERY = "query"


class UnanswerableQueryError(Exception):
    """The question is not an inspect query this clerk can file."""


UNANSWERABLE_QUERY = "We cannot answer that query"


class ConfirmationRequiredError(PermissionError):
    """Operator has not confirmed the pending action."""


class CapabilityError(PermissionError):
    """File sync grant is missing, spent, or scoped to a different clip."""


@dataclass(frozen=True)
class ClassifiedInput:
    intent: Intent
    raw: str
    target: str


@dataclass
class PendingLinkAdmission:
    intent: Intent
    target: str
    confirmed: bool = False


@dataclass(frozen=True)
class WatchHandle:
    job_id: str
    events_url: str
    hx_ext: str
    html: str


@dataclass
class FileSyncGrant:
    clip_path: Path
    capability: str = field(default="sync_clip")
    used: bool = False


def is_clear_command(typed: str) -> bool:
    """Bare ``clear`` empties the result surface. Not a fifth intent; not MCP."""
    return (typed or "").strip().casefold() == "clear"


def clear_results() -> str:
    """HTML that empties ``#result``. Non-empty so HTMX still swaps (empty body is skipped)."""
    return "<!-- clear -->"


def resolve_operator_intent(typed: str) -> ClassifiedInput:
    """One door per submission. QUERY is the remainder. The model does not invent a fifth."""
    raw = typed if typed is not None else ""
    if not raw.strip():
        raise ValueError("typed input is required")
    text = raw.strip().strip('"')
    url = _http_url(text)
    if url is not None:
        return ClassifiedInput(intent=Intent.LINK, raw=raw, target=url)
    path = _file_path(text)
    if path is not None:
        return ClassifiedInput(intent=Intent.FILE, raw=raw, target=path)
    if _WATCH_BARE.fullmatch(text) is not None:
        # Bare watch/follow: till shows SSE for every open job.
        return ClassifiedInput(intent=Intent.WATCH, raw=raw, target="")
    watched = _WATCH_LINE.fullmatch(text) or _JOB_LINE.fullmatch(text)
    if watched is not None:
        return ClassifiedInput(intent=Intent.WATCH, raw=raw, target=watched.group("id"))
    return ClassifiedInput(intent=Intent.QUERY, raw=raw, target=text)


def _http_url(text: str) -> str | None:
    try:
        return _require_http_url(text)
    except ValueError:
        return None


def _file_path(text: str) -> str | None:
    if text.lower().startswith("file:"):
        parsed = urlparse(text)
        path = unquote(parsed.path or "")
        if parsed.netloc and parsed.netloc not in {"localhost", "127.0.0.1"}:
            path = f"//{parsed.netloc}{path}"
        if re.match(r"^/[A-Za-z]:", path):
            path = path[1:]
        return path.replace("/", "\\") if _WIN_PATH.match(path.replace("/", "\\")) else path
    if _WIN_PATH.match(text) or text.startswith("\\\\") or text.startswith("/"):
        return text
    candidate = Path(text)
    if candidate.is_file():
        return str(candidate)
    return None


def prepare_link_admission(url: str) -> PendingLinkAdmission:
    target = _require_http_url(url)
    return PendingLinkAdmission(intent=Intent.LINK, target=target, confirmed=False)


def confirm_link_admission(
    pending: PendingLinkAdmission,
    *,
    confirmed: bool,
    admit: Callable[[str], str],
) -> str:
    if not confirmed:
        raise ConfirmationRequiredError("link admission requires confirmation")
    pending.confirmed = True
    return admit(pending.target)


def unanswerable_html() -> str:
    return f"<p>{html.escape(UNANSWERABLE_QUERY, quote=True)}</p>"


def answer_question(text: str, *, ledger_reader: Callable[[str], str]) -> str:
    question = text if text is not None else ""
    if not question.strip():
        raise ValueError("question text is required")
    answer = ledger_reader(question)
    return f"<p>{html.escape(str(answer), quote=True)}</p>"


_HEX_JOB_ID = re.compile(r"\b[a-fA-F0-9]{32}\b")
_NAMED_JOB_ID = re.compile(r"\bjob[-_][A-Za-z0-9._-]+\b", re.IGNORECASE)


class QuestionRoute(Protocol):
    """One drawer in the QUERY filing table. Match + tool + args; no MCP side effects."""

    def matches(self, lower: str, raw: str) -> bool: ...

    def tool_name(self, lower: str, raw: str) -> str: ...

    def arguments(self, lower: str, raw: str) -> dict[str, object]: ...


class UploadHistoryRoute:
    def matches(self, lower: str, raw: str) -> bool:
        return _is_upload_history(lower)

    def tool_name(self, lower: str, raw: str) -> str:
        return "upload.history"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        arguments: dict[str, object] = {"hours": 24}
        if "fail" in lower:
            arguments["status"] = "failed"
        return arguments


class UploadSearchRoute:
    def matches(self, lower: str, raw: str) -> bool:
        return "upload" in lower and _topic_needle(raw) != raw.strip()

    def tool_name(self, lower: str, raw: str) -> str:
        return "upload.search"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        return {"needle": _topic_needle(raw)}


class HarnessRoute:
    def matches(self, lower: str, raw: str) -> bool:
        return _is_eval_report_query(lower)

    def tool_name(self, lower: str, raw: str) -> str:
        return "harness.report"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        arguments: dict[str, object] = {}
        topic = _eval_needle(raw)
        if topic:
            arguments["needle"] = topic
        return arguments


class CostRoute:
    def matches(self, lower: str, raw: str) -> bool:
        return _is_cost_query(lower)

    def tool_name(self, lower: str, raw: str) -> str:
        job_id = _job_id_in(raw)
        if _wants_cost_summary(lower) and not job_id:
            return "cost.summarize"
        return "cost.search"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        job_id = _job_id_in(raw)
        if _wants_cost_summary(lower) and not job_id:
            group = "provider" if "provider" in lower else "model"
            return {"group_by": group}
        arguments: dict[str, object] = {}
        if job_id:
            arguments["job_id"] = job_id
        if "fail" in lower:
            arguments["succeeded"] = False
        topic = _topic_needle(raw)
        if topic and topic != raw.strip():
            arguments["needle"] = topic
        return arguments


class ShelfRoute:
    def matches(self, lower: str, raw: str) -> bool:
        return "shelf" in lower or "publish queue" in lower or "carry" in lower

    def tool_name(self, lower: str, raw: str) -> str:
        return "shelf.list"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        arguments: dict[str, object] = {}
        if "older" in lower or "two night" in lower:
            arguments["carry_older_than_hours"] = 48
        return arguments


class DecisionRoute:
    def matches(self, lower: str, raw: str) -> bool:
        return any(
            token in lower for token in ("why", "reason", "decision", "rejected", "kept")
        )

    def tool_name(self, lower: str, raw: str) -> str:
        return "decision.search"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        return {"needle": _decision_needle(raw)}


class CandidateRoute:
    def matches(self, lower: str, raw: str) -> bool:
        return "candidate" in lower or "creator" in lower

    def tool_name(self, lower: str, raw: str) -> str:
        return "candidate.search"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        creator = _creator_needle(raw)
        arguments: dict[str, object] = {}
        if creator:
            arguments["creator"] = creator
            return arguments
        topic = _topic_needle(raw)
        if " " not in topic and topic:
            arguments["candidate_id"] = topic
        else:
            arguments["needle"] = topic or raw.strip()
        return arguments


class JobBareIdRoute:
    """Pasted id alone → job.status before any job-list phrasing."""

    def matches(self, lower: str, raw: str) -> bool:
        job_id = _job_id_in(raw)
        return bool(job_id and _is_only_job_id(raw, job_id))

    def tool_name(self, lower: str, raw: str) -> str:
        return "job.status"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        return {"job_id": _job_id_in(raw) or ""}


class JobListRoute:
    def matches(self, lower: str, raw: str) -> bool:
        if "job" not in lower:
            return False
        if any(token in lower for token in ("fail", "failed")):
            return True
        if any(
            token in lower
            for token in ("succeed", "succeeded", "success", "completed", "complete")
        ):
            return True
        return any(
            token in lower
            for token in ("today", "list", "which", "show", "return", "search")
        )

    def tool_name(self, lower: str, raw: str) -> str:
        if any(token in lower for token in ("fail", "failed")):
            return "ledger.search"
        return "job.search"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        if any(token in lower for token in ("fail", "failed")):
            return {"needle": "", "kind": "jobs", "status": "FAILED"}
        if any(
            token in lower
            for token in ("succeed", "succeeded", "success", "completed", "complete")
        ):
            return {"needle": "", "status": "COMPLETED"}
        return {"needle": ""}


class JobStatusRoute:
    """Any remaining line that names a job id."""

    def matches(self, lower: str, raw: str) -> bool:
        return _job_id_in(raw) is not None

    def tool_name(self, lower: str, raw: str) -> str:
        return "job.status"

    def arguments(self, lower: str, raw: str) -> dict[str, object]:
        return {"job_id": _job_id_in(raw) or ""}


QUESTION_ROUTES: tuple[QuestionRoute, ...] = (
    UploadHistoryRoute(),
    UploadSearchRoute(),
    HarnessRoute(),
    CostRoute(),
    ShelfRoute(),
    DecisionRoute(),
    CandidateRoute(),
    JobBareIdRoute(),
    JobListRoute(),
    JobStatusRoute(),
)


def route_question(text: str) -> tuple[str, dict[str, object]]:
    """Map a question to one inspect tool. OpenClaw owns this table; the model does not."""
    question = text if text is not None else ""
    if not question.strip():
        raise ValueError("question text is required")
    lower = question.casefold()
    for route in QUESTION_ROUTES:
        if route.matches(lower, question):
            return route.tool_name(lower, question), route.arguments(lower, question)
    raise UnanswerableQueryError(UNANSWERABLE_QUERY)


_COPYABLE_JOB_ID = re.compile(
    r"(&quot;(?:id|job_id)&quot;:\s*&quot;)"
    r"((?:job[-_][A-Za-z0-9._-]+|[A-Fa-f0-9]{32}))"
    r"(&quot;)",
    flags=re.IGNORECASE,
)


def format_inspect_html(tool_name: str, records: object) -> str:
    """JSON inspect answer. Job ids are copy buttons. Values stay escaped."""
    payload = json.dumps(_jsonable(records), indent=2, default=str)
    escaped = html.escape(payload, quote=True)

    def _button(match: re.Match[str]) -> str:
        job_id = match.group(2)
        safe = html.escape(job_id, quote=True)
        return (
            f'{match.group(1)}<button type="button" class="copy-id" '
            f'data-copy="{safe}" title="Copy job id">{safe}</button>{match.group(3)}'
        )

    marked = _COPYABLE_JOB_ID.sub(_button, escaped)
    tool = html.escape(tool_name, quote=True)
    return f'<pre class="inspect"><span class="inspect-tool">{tool}</span>\n{marked}</pre>'


def _accepted_proposal(
    proposed: object,
) -> tuple[str | None, dict[str, object]]:
    """A proposer may name an inspect tool. Forbidden or unknown names are refused."""
    if not isinstance(proposed, tuple) or len(proposed) != 2:
        return None, {}
    tool_name, arguments = proposed
    if not isinstance(tool_name, str) or not isinstance(arguments, dict):
        return None, {}
    if tool_name in FORBIDDEN_MCP_TOOLS or tool_name not in ALLOWED_MCP_TOOLS:
        return None, {}
    return tool_name, arguments


def inspect_mcp_call(
    conn: object,
) -> Callable[[str, dict[str, object] | None], object]:
    """Composition helper: ui may import operator_mcp; door/search_policy must not."""
    from operator_mcp.tools import call_tool

    def call(name: str, payload: dict[str, object] | None) -> object:
        return call_tool(conn, name, payload or {})

    return call


def handle_question(
    conn: object,
    text: str,
    *,
    propose_tool: Callable[[str], tuple[str, dict[str, object]] | None] | None = None,
    mcp_call: Callable[[str, dict[str, object] | None], object] | None = None,
) -> str:
    """Answer from inspect tools. Does not admit, sync, or upload."""
    if mcp_call is None:
        mcp_call = inspect_mcp_call(conn)

    if propose_tool is not None:
        tool_name, arguments = _accepted_proposal(propose_tool(text))
        if tool_name is None:
            return unanswerable_html()
        try:
            records = consult_mcp(tool_name, arguments, call=mcp_call)
        except PermissionError:
            return unanswerable_html()
        if records is None:
            return unanswerable_html()
        return format_inspect_html(tool_name, records)

    try:
        tool_name, arguments = route_question(text)
    except UnanswerableQueryError:
        return unanswerable_html()
    except ValueError:
        return unanswerable_html()

    try:
        records = consult_mcp(tool_name, arguments, call=mcp_call)
    except PermissionError:
        return unanswerable_html()
    if records is None:
        return unanswerable_html()
    records = enrich_inspect_records(tool_name, arguments, records, call=mcp_call)
    return format_inspect_html(tool_name, records)


def enrich_inspect_records(
    tool_name: str,
    arguments: dict[str, object],
    records: object,
    *,
    call: Callable[[str, dict[str, object] | None], object],
) -> object:
    """Side drawers the keyword clerk already attaches. Primary rows stay as fetched."""
    if tool_name == "decision.search":
        try:
            costs = consult_mcp("cost.search", {}, call=call)
        except PermissionError:
            costs = ()
        return _attach_models(records, costs)
    if tool_name == "harness.report":
        try:
            costs = consult_mcp("cost.search", {}, call=call)
        except PermissionError:
            costs = ()
        return _attach_harness_costs(records, costs)
    if tool_name == "job.status":
        job_id = str((arguments or {}).get("job_id") or "").strip()
        return _complete_job_picture(job_id, records, call=call)
    return records


def _is_eval_report_query(lower: str) -> bool:
    if (
        "eval" not in lower
        and "harness" not in lower
        and not re.search(r"\breports?\b", lower)
    ):
        return False
    if any(
        token in lower
        for token in ("cost", "spend", "usd", "billed", "quota", "429")
    ):
        return False
    if _wants_cost_summary(lower):
        return False
    return True


def _is_cost_query(lower: str) -> bool:
    if any(
        token in lower
        for token in ("cost", "spend", "usd", "billed", "telemetry", "quota")
    ):
        return True
    if "429" in lower:
        return True
    if "model" in lower and any(
        token in lower for token in ("fail", "most", "which", "spent", "call")
    ):
        return True
    return False


def _wants_cost_summary(lower: str) -> bool:
    return any(
        token in lower
        for token in ("most", "which model", "summar", "total", "by model", "by provider")
    )


def _is_upload_history(lower: str) -> bool:
    uploadish = any(token in lower for token in ("upload", "posted", "youtube", "instagram", "tiktok"))
    historyish = any(token in lower for token in ("fail", "retry", "history", "last 24", "24 hour"))
    return uploadish and historyish


def _is_only_job_id(text: str, job_id: str) -> bool:
    stripped = (text or "").strip().strip('"').strip("'")
    return stripped.casefold() == job_id.casefold()


def _job_id_in(text: str) -> str | None:
    hex_id = _HEX_JOB_ID.search(text)
    if hex_id:
        return hex_id.group(0)
    named = _NAMED_JOB_ID.search(text)
    if named:
        return named.group(0)
    return None


_DECISION_FILLER = frozenset(
    {
        "why",
        "were",
        "was",
        "the",
        "this",
        "that",
        "clip",
        "clips",
        "job",
        "jobs",
        "kept",
        "keep",
        "reason",
        "reasons",
        "for",
        "of",
        "a",
        "an",
        "completed",
        "complete",
        "decision",
        "decisions",
        "rejected",
        "search",
        "show",
        "list",
        "return",
        "please",
    }
)


def _decision_needle(text: str) -> str:
    """Leftover topic after stripping why/reason/job filler. Empty lists every decision."""
    topic = _topic_needle(text)
    if topic != (text or "").strip():
        return topic
    leftover = [
        token
        for token in re.findall(r"[A-Za-z0-9._-]+", topic)
        if token.casefold() not in _DECISION_FILLER
    ]
    return " ".join(leftover)


def _attach_models(records: object, costs: object) -> object:
    """Copy unique cost-ledger models onto each decision row. Does not reprice."""
    if not isinstance(records, (list, tuple)):
        return records
    by_job: dict[str, list[str]] = {}
    if isinstance(costs, (list, tuple)):
        for row in costs:
            if not isinstance(row, dict):
                continue
            job_id = str(row.get("job_id") or "").strip()
            model = str(row.get("model") or "").strip()
            if not job_id or not model:
                continue
            seen = by_job.setdefault(job_id, [])
            if model not in seen:
                seen.append(model)
    attached: list[object] = []
    for item in records:
        if not isinstance(item, dict):
            attached.append(item)
            continue
        job_id = str(item.get("job_id") or "").strip()
        attached.append({**item, "models": list(by_job.get(job_id, ()))})
    return tuple(attached)


def _inspect_or_empty(
    name: str,
    payload: dict[str, object],
    *,
    call: Callable[[str, dict[str, object] | None], object],
) -> object:
    try:
        return consult_mcp(name, payload, call=call)
    except PermissionError:
        return ()


def _complete_job_picture(
    job_id: str,
    snapshot: object,
    *,
    call: Callable[[str, dict[str, object] | None], object],
) -> object:
    """One job dossier: ledger snapshot plus reason, model, cost, and harness."""
    if not isinstance(snapshot, dict) or not job_id:
        return snapshot
    decisions = _inspect_or_empty(
        "decision.search", {"needle": "", "job_id": job_id}, call=call
    )
    costs_for_job = _inspect_or_empty(
        "cost.search", {"job_id": job_id}, call=call
    )
    costs_mentioning = _inspect_or_empty(
        "cost.search", {"needle": job_id}, call=call
    )
    costs = _unique_cost_rows(costs_for_job, costs_mentioning)
    decisions = _attach_models(decisions, costs)
    fixture_ids = [
        str(row.get("fixture_id") or "").strip()
        for row in costs
        if isinstance(row, dict) and str(row.get("fixture_id") or "").strip()
    ]
    harness = _inspect_or_empty(
        "harness.report", {"needle": job_id}, call=call
    )
    extra: list[object] = []
    for fixture_id in fixture_ids:
        extra.extend(
            _as_records(
                _inspect_or_empty(
                    "harness.report", {"fixture_id": fixture_id}, call=call
                )
            )
        )
    return {
        **snapshot,
        "decisions": _as_records(decisions),
        "models": _models_from_costs(costs),
        "costs": costs,
        "harness": _unique_harness_reports(_as_records(harness) + extra),
    }


def _models_from_costs(costs: list[dict[str, object]]) -> list[str]:
    models: list[str] = []
    for row in costs:
        model = str(row.get("model") or "").strip()
        if model and model not in models:
            models.append(model)
    return models


def _as_records(value: object) -> list[object]:
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, list):
        return list(value)
    if value is None:
        return []
    return [value]


def _unique_cost_rows(*groups: object) -> list[dict[str, object]]:
    seen: set[tuple[object, ...]] = set()
    merged: list[dict[str, object]] = []
    for group in groups:
        for row in _as_records(group):
            if not isinstance(row, dict):
                continue
            key = (
                row.get("provider"),
                row.get("model"),
                row.get("fixture_id"),
                row.get("job_id"),
                row.get("billed_units"),
                row.get("estimated_usd"),
                row.get("http_status"),
                row.get("succeeded"),
            )
            if key in seen:
                continue
            seen.add(key)
            merged.append(row)
    return merged


def _unique_harness_reports(rows: list[object]) -> list[object]:
    seen: set[tuple[object, ...]] = set()
    unique: list[object] = []
    for row in rows:
        if not isinstance(row, dict):
            unique.append(row)
            continue
        key = (row.get("fixture_id"), str(row.get("ran_at") or ""), row.get("clip_count"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def _attach_harness_costs(records: object, costs: object) -> object:
    """Copy cost-ledger rows onto each harness report by fixture_id. Does not reprice."""
    if not isinstance(records, (list, tuple)):
        return records
    by_fixture: dict[str, list[dict[str, object]]] = {}
    if isinstance(costs, (list, tuple)):
        for row in costs:
            if not isinstance(row, dict):
                continue
            fixture_id = str(row.get("fixture_id") or "").strip()
            if not fixture_id:
                continue
            by_fixture.setdefault(fixture_id, []).append(row)
    attached: list[object] = []
    for item in records:
        if not isinstance(item, dict):
            attached.append(item)
            continue
        fixture_id = str(item.get("fixture_id") or "").strip()
        attached.append({**item, "costs": list(by_fixture.get(fixture_id, ()))})
    return tuple(attached)


_EVAL_FILLER = frozenset(
    {
        "eval",
        "harness",
        "output",
        "outputs",
        "result",
        "results",
        "report",
        "reports",
        "show",
        "list",
        "the",
        "of",
        "a",
        "an",
        "please",
        "view",
        "see",
        "query",
        "queries",
        "via",
        "for",
        "fixture",
        "fixtures",
    }
)


def _eval_needle(text: str) -> str:
    leftover = [
        token
        for token in re.findall(r"[A-Za-z0-9._-]+", text or "")
        if token.casefold() not in _EVAL_FILLER
    ]
    return " ".join(leftover)


def _topic_needle(text: str) -> str:
    question = text if text is not None else ""
    lower = question.casefold()
    for marker in (
        "mentioning ",
        "mention ",
        "containing ",
        "contains ",
        "about ",
        "from creator ",
        "from ",
        "find candidate ",
        "find candidates ",
        "search decisions ",
        "search decision ",
        "search rejected clips ",
        "locate decision ",
        "find creator ",
    ):
        at = lower.find(marker)
        if at >= 0:
            return question[at + len(marker) :].strip().rstrip(".?!")
    return question.strip()


def _creator_needle(text: str) -> str:
    named = re.search(r"creator\s+([A-Za-z0-9._-]+)", text, flags=re.IGNORECASE)
    if named:
        return named.group(1).rstrip("._-")
    from_match = re.search(r"\bfrom\s+([A-Za-z0-9._-]+)", text, flags=re.IGNORECASE)
    if from_match:
        return from_match.group(1).rstrip("._-")
    return ""


def _jsonable(value: object) -> object:
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return value


ALLOWED_MCP_TOOLS = frozenset(
    {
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
)
FORBIDDEN_MCP_TOOLS = frozenset(
    {
        "publish",
        "upload",
        "delete",
        "sync",
        "approve",
        "confirm",
        "admit",
        "execute",
    }
)


def consult_mcp(
    tool_name: str,
    arguments: dict[str, object] | None,
    *,
    call: Callable[[str, dict[str, object] | None], object],
) -> object:
    name = (tool_name or "").strip()
    if name in FORBIDDEN_MCP_TOOLS:
        raise PermissionError(f"OpenClaw must not use MCP for {name}")
    if name not in ALLOWED_MCP_TOOLS:
        raise PermissionError(f"OpenClaw MCP tool is not an inspect tool: {name}")
    return call(name, arguments)


def watch_stream_html(
    job_id: str,
    *,
    status: str | None = None,
    current_step: str | None = None,
    error: str | None = None,
) -> str:
    """Inner markup for WATCH. Same shape on first paint and on each SSE ``message``."""
    safe_id = html.escape(job_id if job_id is not None else "")
    status_text = html.escape(status) if status else "…"
    step_text = html.escape(current_step) if current_step else "—"
    error_block = (
        f'<p class="watch-error">{html.escape(error)}</p>' if error else ""
    )
    return (
        f"<h2>Job {safe_id}</h2>"
        f'<p class="watch-status">status {status_text} · step {step_text}</p>'
        f"<p>watching {safe_id}</p>"
        f"{error_block}"
    )


def watch_card_html(
    job_id: str,
    *,
    status: str | None = None,
    current_step: str | None = None,
    error: str | None = None,
) -> str:
    """One tagged card. Bare-watch first paint and each board SSE message share this shape."""
    identifier = job_id if job_id is not None else ""
    if not identifier.strip() or not _JOB_ID_RE.fullmatch(identifier):
        raise ValueError("job id is blank or unsafe")
    body = watch_stream_html(
        identifier,
        status=status,
        current_step=current_step,
        error=error,
    )
    safe_id = html.escape(identifier, quote=True)
    return (
        f'<article class="watch-card" id="watch-job-{safe_id}" data-job-id="{safe_id}">'
        f"{body}"
        f"</article>"
    )


def watch_board_html(job_ids: list[str], cards: list[str]) -> str:
    """One sse-connect for the frozen paint-order id list. Cards do not open their own streams."""
    ids = ",".join(job_ids)
    events_url = html.escape(f"/watch/events?ids={ids}", quote=True)
    return (
        f'<div hx-ext="sse" sse-connect="{events_url}">'
        f"{''.join(cards)}"
        f"</div>"
    )


def attach_watch(
    job_id: str,
    *,
    status: str | None = None,
    current_step: str | None = None,
    error: str | None = None,
) -> WatchHandle:
    identifier = job_id if job_id is not None else ""
    if not identifier.strip() or not _JOB_ID_RE.fullmatch(identifier):
        raise ValueError("job id is blank or unsafe")
    events_url = f"/jobs/{identifier}/events"
    body = watch_stream_html(
        identifier,
        status=status,
        current_step=current_step,
        error=error,
    )
    fragment = (
        f'<article hx-ext="sse" sse-connect="{events_url}" sse-swap="message">'
        f"{body}"
        f"</article>"
    )
    return WatchHandle(
        job_id=identifier,
        events_url=events_url,
        hx_ext="sse",
        html=fragment,
    )


def grant_file_sync(clip_path: Path | str) -> FileSyncGrant:
    raw = "" if clip_path is None else str(clip_path).strip()
    if not raw:
        raise ValueError("clip path is required")
    path = Path(raw).expanduser().resolve()
    if path.is_dir():
        raise ValueError("clip path must be a file, not a folder")
    if not path.is_file():
        raise ValueError("clip path is not a file")
    return FileSyncGrant(clip_path=path, capability="sync_clip", used=False)


def execute_file_sync(
    grant: FileSyncGrant,
    *,
    clip_path: Path | str,
    confirmed: bool,
    sync_fn: Callable[[Path], None],
) -> None:
    if not confirmed:
        raise ConfirmationRequiredError("file sync requires confirmation")
    if grant.used:
        raise CapabilityError("file sync grant is already spent")
    requested = Path(clip_path).resolve()
    if requested != grant.clip_path.resolve():
        raise CapabilityError("file sync grant does not cover this clip")
    sync_fn(requested)
    grant.used = True


def link_confirm_html(url: str) -> str:
    pending = prepare_link_admission(url)
    safe = html.escape(pending.target, quote=True)
    return (
        f"<article><p>Admit <code>{safe}</code>?</p>"
        f'<form hx-post="/search/confirm" hx-target="#result" hx-swap="innerHTML">'
        f'<input type="hidden" name="url" value="{safe}" />'
        f'<button type="submit" name="confirmed" value="true">Confirm</button>'
        f"</form></article>"
    )


def file_confirm_html(clip_path: Path | str) -> str:
    grant = grant_file_sync(clip_path)
    safe = html.escape(str(grant.clip_path), quote=True)
    return (
        f"<article><p>Sync <code>{safe}</code> to the VPS?</p>"
        f'<form hx-post="/search/file/confirm" hx-target="#result" hx-swap="innerHTML">'
        f'<input type="hidden" name="clip_path" value="{safe}" />'
        f'<button type="submit" name="confirmed" value="true">Confirm</button>'
        f"</form></article>"
    )


def _require_http_url(url: str) -> str:
    text = url if url is not None else ""
    if not text.strip():
        raise ValueError("url is required")
    parts = urlsplit(text)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ValueError("url must be http or https")
    return text
