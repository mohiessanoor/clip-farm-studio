"""Meaning-based evidence from a transcript. The provider does not cut."""

import json
import os

import httpx

import envfile

envfile.load_env()

from domain.signal import Signal, SignalKind
from workshop.gemini_batch import GeminiBatchError, json_from_batch
from workshop.transcript import Transcript, Word

SEMANTIC_MODEL = "gemini-3.1-flash-lite"
SEMANTIC_FALLBACK_MODEL = "deepseek-flash"
_DEEPSEEK_CHAT = "https://api.deepseek.com/v1/chat/completions"
_INSTRUCTION = (
    "Name the spoken passages that would work as short clips. "
    "Return JSON with one key passages, a list of objects with text "
    "(the spoken words) and optional score from 0 to 1. "
    "Copy the words exactly as they appear. Do not paraphrase. "
    "Do not include timestamps."
)


class SemanticError(Exception):
    """The semantic payload could not be turned into signals."""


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
        text = passage["text"]
        cursor = 0
        while True:
            found = joined.find(text, cursor)
            if found < 0:
                break
            covered = _covered(spans, found, found + len(text))
            if covered is not None:
                signals.append(
                    Signal(
                        job_id=job_id,
                        kind=SignalKind.SEMANTIC,
                        start=covered[0].start,
                        end=covered[-1].end,
                        score=passage["score"],
                        metadata={"passage": text},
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


def semantic_from_transcript(job_id: str, transcript: Transcript) -> tuple[Signal, ...]:
    """Gemini batch first. DeepSeek when Gemini is missing or busy."""
    request = semantic_request(transcript)
    try:
        payload = json_from_batch(SEMANTIC_MODEL, request)
    except GeminiBatchError as exc:
        wrapped = SemanticError(str(exc))
        if not _gemini_busy(wrapped):
            raise wrapped from exc
        payload = _payload_from_deepseek(transcript)
    return semantic_signals(job_id, transcript, payload)


def _env_key(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value and name == "DEEPSEEK":
        value = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not value:
        raise SemanticError(f"{name} is not set")
    return value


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


def _payload_from_deepseek(transcript: Transcript) -> object:
    key = _env_key("DEEPSEEK")
    spoken = " ".join(word.text for word in transcript.words)
    try:
        response = httpx.post(
            _DEEPSEEK_CHAT,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": SEMANTIC_FALLBACK_MODEL,
                "messages": [
                    {"role": "system", "content": _INSTRUCTION},
                    {"role": "user", "content": spoken},
                ],
                "response_format": {"type": "json_object"},
            },
            timeout=120.0,
        )
    except httpx.HTTPError as exc:
        detail = str(exc).strip() or exc.__class__.__name__
        raise SemanticError(f"{SEMANTIC_FALLBACK_MODEL} failed: {detail}") from exc
    if response.status_code != 200:
        raise SemanticError(f"{SEMANTIC_FALLBACK_MODEL} failed: request failed: {response.status_code}")
    try:
        body = response.json()
    except Exception as exc:
        raise SemanticError(f"{SEMANTIC_FALLBACK_MODEL} failed: did not return JSON") from exc
    choices = body.get("choices") if isinstance(body, dict) else None
    message = choices[0].get("message") if isinstance(choices, list) and choices else None
    raw = message.get("content") if isinstance(message, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        raise SemanticError(f"{SEMANTIC_FALLBACK_MODEL} failed: returned no text")
    try:
        return json.loads(raw, strict=False)
    except json.JSONDecodeError as exc:
        raise SemanticError(f"{SEMANTIC_FALLBACK_MODEL} failed: did not return JSON") from exc


def _passages(payload: object) -> tuple[dict[str, object], ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("passages"), list):
        raise SemanticError("semantic payload is not passages")
    parsed: list[dict[str, object]] = []
    for item in payload["passages"]:
        if not isinstance(item, dict):
            raise SemanticError("semantic payload is not passages")
        text = item.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        parsed.append({"text": " ".join(text.split()), "score": _score(item.get("score"))})
    return tuple(parsed)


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
