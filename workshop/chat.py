"""Crowd energy on the timeline. The provider does not cut."""

import json
import os
from pathlib import Path

import httpx

import envfile

envfile.load_env()

from domain.signal import Signal, SignalKind
from workshop.chat_export import normalize_chat_export
from workshop.gemini_batch import GeminiBatchError, json_from_batch

#deepseek because theres less censorship and trained on more appropriate data.

CHAT_MODEL = "deepseek-flash"
CHAT_FALLBACK_MODEL = "gemini-2.5-flash-lite"
_DEEPSEEK_CHAT = "https://api.deepseek.com/v1/chat/completions"
_PEAK_SECONDS = 1.0
_INSTRUCTION = (
    "Find peaks of chat activity that would mark a clip-worthy moment. "
    "Return JSON with one key peaks, a list of objects with time "
    "(seconds from the start of the stream) and optional score from 0 to 1. "
    "Do not name words, clip starts, or clip ends."
)


class ChatError(Exception):
    """The chat payload could not be turned into signals."""


def read_chat_log(media: Path, tray: Path | None = None) -> str:
    """A sidecar named chat.json, in the tray first, then beside the media file."""
    candidates: list[Path] = []
    if tray is not None:
        candidates.append(tray / "chat.json")
    candidates.append(media.parent / "chat.json")
    candidates.append(media.with_name(f"{media.stem}.chat.json"))
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen or not candidate.is_file():
            continue
        seen.add(resolved)
        try:
            return normalize_chat_export(candidate.read_text(encoding="utf-8"))
        except OSError as exc:
            raise ChatError("chat export could not be read") from exc
    return ""


def chat_signals(job_id: str, payload: object) -> tuple[Signal, ...]:
    """A peak is a time and a strength. start/end/text on the payload are discarded."""
    peaks = _peaks(payload)
    return tuple(
        Signal(
            job_id=job_id,
            kind=SignalKind.CHAT,
            start=peak["time"],
            end=peak["time"] + _PEAK_SECONDS,
            score=peak["score"],
            metadata={},
        )
        for peak in peaks
    )


def chat_request(log: str) -> dict[str, object]:
    """Stable instruction first. The chat log is the part that changes."""
    return {
        "model": CHAT_MODEL,
        "messages": [
            {"role": "system", "content": _INSTRUCTION},
            {"role": "user", "content": log},
        ],
        "response_format": {"type": "json_object"},
    }


def chat_from_log(job_id: str, log: str) -> tuple[Signal, ...]:
    """DeepSeek first. Gemini batch when DeepSeek is missing or busy."""
    text = log.strip()
    if not text:
        return ()
    try:
        payload = _payload_from_deepseek(text)
    except ChatError as exc:
        if not _deepseek_busy(exc):
            raise
        try:
            payload = json_from_batch(CHAT_FALLBACK_MODEL, _gemini_request(text))
        except GeminiBatchError as exc:
            raise ChatError(str(exc)) from exc
    return chat_signals(job_id, payload)


def _peaks(payload: object) -> tuple[dict[str, float], ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("peaks"), list):
        raise ChatError("chat payload is not peaks")
    parsed: list[dict[str, float]] = []
    for item in payload["peaks"]:
        if not isinstance(item, dict):
            raise ChatError("chat payload is not peaks")
        raw_time = item.get("time", item.get("timestamp"))
        if isinstance(raw_time, bool) or not isinstance(raw_time, (int, float)):
            continue
        moment = float(raw_time)
        if moment < 0:
            continue
        parsed.append({"time": moment, "score": _score(item.get("score"))})
    return tuple(parsed)


def _score(raw: object) -> float:
    if raw is None:
        return 1.0
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ChatError("chat score is not a number")
    score = float(raw)
    if score < 0:
        raise ChatError("chat score is negative")
    return score


def _env_key(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value and name == "DEEPSEEK":
        value = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not value:
        raise ChatError(f"{name} is not set")
    return value


def _deepseek_busy(exc: ChatError) -> bool:
    detail = str(exc).lower()
    return any(
        marker in detail
        for marker in (
            "deepseek is not set",
            "429",
            "503",
            "busy",
            "resource_exhausted",
            "unavailable",
            "overloaded",
        )
    )


def _payload_from_deepseek(log: str) -> object:
    key = _env_key("DEEPSEEK")
    request = chat_request(log)
    try:
        response = httpx.post(
            _DEEPSEEK_CHAT,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=request,
            timeout=120.0,
        )
    except httpx.HTTPError as exc:
        detail = str(exc).strip() or exc.__class__.__name__
        raise ChatError(f"{CHAT_MODEL} failed: {detail}") from exc
    if response.status_code != 200:
        raise ChatError(f"{CHAT_MODEL} failed: request failed: {response.status_code}")
    try:
        body = response.json()
    except Exception as exc:
        raise ChatError(f"{CHAT_MODEL} failed: did not return JSON") from exc
    choices = body.get("choices") if isinstance(body, dict) else None
    message = choices[0].get("message") if isinstance(choices, list) and choices else None
    raw = message.get("content") if isinstance(message, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        raise ChatError(f"{CHAT_MODEL} failed: returned no text")
    try:
        return json.loads(raw, strict=False)
    except json.JSONDecodeError as exc:
        raise ChatError(f"{CHAT_MODEL} failed: did not return JSON") from exc


def _gemini_request(log: str) -> dict[str, object]:
    return {
        "contents": [{"parts": [{"text": log}], "role": "user"}],
        "config": {
            "system_instruction": _INSTRUCTION,
            "response_mime_type": "application/json",
        },
    }
