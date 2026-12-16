"""Semantic provider. Meaning-based evidence from a transcript. The provider does not cut."""

import json
from dataclasses import dataclass

from aigateway import GatewayError, exchange
from config.credentials import SemanticCredentials
from domain.signal import Signal, SignalKind
from workshop.transcript import Transcript, Word

SEMANTIC_MODEL = "gemini-3.1-flash-lite"
SEMANTIC_FALLBACK_MODEL = "deepseek-flash"
_INSTRUCTION = (
    "Name the spoken passages that would work as short clips. "
    "Return JSON with one key passages, a list of objects with text "
    "(the spoken words), reason (one short sentence why this passage "
    "works as a clip), and optional score from 0 to 1. "
    "Copy the words exactly as they appear. Do not paraphrase. "
    "Do not include timestamps."
)


class SemanticError(Exception):
    """The semantic payload could not be turned into signals."""


@dataclass(frozen=True)
class _Passage:
    text: str
    score: float
    reason: str


def semantic_signals(
    job_id: str,
    transcript: Transcript,
    payload: object,
) -> tuple[Signal, ...]:
    """Map named passages onto transcript clocks. A time in the payload is discarded."""
    passages = _passages(payload)
    joined, spans = _joined(transcript.words)
    signals: list[Signal] = []
    for passage in passages:
        text = passage.text
        cursor = 0
        while True:
            found = joined.find(text, cursor)
            if found < 0:
                break
            covered = _covered(spans, found, found + len(text))
            # A zero-width match is not a window. Drop it. The other passages still stand.
            if covered is not None and covered[-1].end > covered[0].start:
                metadata: dict[str, object] = {"passage": text}
                if passage.reason:
                    metadata["reason"] = passage.reason
                signals.append(
                    Signal(
                        job_id=job_id,
                        kind=SignalKind.SEMANTIC,
                        start=covered[0].start,
                        end=covered[-1].end,
                        score=passage.score,
                        metadata=metadata,
                    )
                )
            cursor = found + len(text)
    return tuple(signals)


def semantic_request(transcript: Transcript) -> dict[str, object]:
    """Stable instruction first. The transcript is the part that changes."""
    spoken = " ".join(word.text for word in transcript.words)
    return {
        "contents": [{"parts": [{"text": spoken}], "role": "user"}],
        "config": {
            "system_instruction": _INSTRUCTION,
            "response_mime_type": "application/json",
        },
    }


def semantic_from_transcript(
    job_id: str,
    transcript: Transcript,
    creds: SemanticCredentials,
) -> tuple[Signal, ...]:
    """Gemini batch first. DeepSeek when Gemini is missing or busy."""
    request = semantic_request(transcript)
    gemini_key = (creds.gemini_api_key or "").strip()
    if not gemini_key:
        payload = _payload_from_deepseek(transcript, creds)
    else:
        try:
            reply = exchange("gemini_batch", SEMANTIC_MODEL, request, creds)
            payload = json.loads(reply.text, strict=False)
        except GatewayError as exc:
            wrapped = SemanticError(str(exc))
            if not _gemini_busy(wrapped):
                raise wrapped from exc
            payload = _payload_from_deepseek(transcript, creds)
        except json.JSONDecodeError as exc:
            raise SemanticError(f"{SEMANTIC_MODEL} failed: did not return JSON") from exc
    return semantic_signals(job_id, transcript, payload)


def _gemini_busy(exc: SemanticError) -> bool:
    detail = str(exc).lower()
    return any(
        marker in detail
        for marker in (
            "gemini_api_key is not set",
            "429",
            "503",
            "busy",
            "resource_exhausted",
            "unavailable",
            "overloaded",
        )
    )


def _payload_from_deepseek(transcript: Transcript, creds: SemanticCredentials) -> object:
    key = (creds.deepseek_api_key or "").strip()
    if not key:
        raise SemanticError("DEEPSEEK is not set")
    spoken = " ".join(word.text for word in transcript.words)
    try:
        reply = exchange(
            "deepseek_chat",
            SEMANTIC_FALLBACK_MODEL,
            {
                "model": SEMANTIC_FALLBACK_MODEL,
                "messages": [
                    {"role": "system", "content": _INSTRUCTION},
                    {"role": "user", "content": spoken},
                ],
                "response_format": {"type": "json_object"},
            },
            creds,
        )
    except GatewayError as exc:
        raise SemanticError(f"{SEMANTIC_FALLBACK_MODEL} failed: {exc}") from exc
    if not reply.text.strip():
        raise SemanticError(f"{SEMANTIC_FALLBACK_MODEL} failed: returned no text")
    try:
        return json.loads(reply.text, strict=False)
    except json.JSONDecodeError as exc:
        raise SemanticError(f"{SEMANTIC_FALLBACK_MODEL} failed: did not return JSON") from exc


def _passages(payload: object) -> tuple[_Passage, ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("passages"), list):
        raise SemanticError("semantic payload is not passages")
    parsed: list[_Passage] = []
    for item in payload["passages"]:
        if not isinstance(item, dict):
            raise SemanticError("semantic payload is not passages")
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        parsed.append(
            _Passage(
                text=" ".join(text.split()),
                score=_score(item.get("score")),
                reason=_reason(item.get("reason")),
            )
        )
    return tuple(parsed)


def _reason(raw: object) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise SemanticError("semantic reason is not a string")
    return " ".join(raw.split())


def _score(raw: object) -> float:
    if raw is None:
        return 1.0
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise SemanticError("semantic score is not a number")
    score = float(raw)
    if score < 0:
        raise SemanticError("semantic score is negative")
    return score


def _joined(words: tuple[Word, ...]) -> tuple[str, tuple[tuple[int, int, Word], ...]]:
    spans: list[tuple[int, int, Word]] = []
    cursor = 0
    for index, word in enumerate(words):
        if index:
            cursor += 1
        start = cursor
        cursor += len(word.text)
        spans.append((start, cursor, word))
    return " ".join(word.text for word in words), tuple(spans)


def _covered(
    spans: tuple[tuple[int, int, Word], ...],
    start: int,
    end: int,
) -> tuple[Word, ...] | None:
    covered = tuple(word for left, right, word in spans if left < end and start < right)
    if not covered:
        return None
    return covered
