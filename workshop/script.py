"""Script provider. The words of one listen clip. No clocks. Credentials are injected, never logged.

Four ears, in order. Workers AI hears first. The first one that returns words is the transcript.
A time on a model reply is discarded. The aligner owns the clock.
Each ear that fails must give a reason. The reason names that ear.
An API call is tried once, then three more times. The waits are 1s, 2s, and 4s.
After those retries the next ear hears the clip.
DeepSeek is the last ear. It hears short wav pieces, not the ten-minute flac.
The tray keeps script_telemetry.json: model, calls, 429s, cost estimate, success vs failure.
"""

import base64
import json
import tempfile
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from functools import partial
from pathlib import Path
from typing import TypeVar

from aigateway import GatewayError, exchange
from aigateway.quotas import estimate_script_usd, workers_neurons
from config.credentials import ScriptCredentials
from workshop.extract import extract_wav_chunks

_PROMPT = (
    "Transcribe only the spoken words in this audio. "
    'Return JSON with one key "text" (a single string of the speech). '
    "Do not include timestamps, speakers, labels, or commentary."
)
# A 10-minute listen clip is one JSON string. The model ceiling keeps that string from being cut off.
_MAX_OUTPUT_TOKENS = 65_536
_WORKERS_MODEL = "@cf/openai/whisper-large-v3-turbo"
# One try, then three retries. Each wait is twice the one before it.
_RETRY_WAITS = (1.0, 2.0, 4.0)
_T = TypeVar("_T")
_EAR_MODELS = {
    "workers-ai whisper-large-v3-turbo": _WORKERS_MODEL,
    "assemblyai universal-2": "universal-2",
    "gemini-2.5-flash": "gemini-2.5-flash",
    "deepseek": "deepseek",
}


class ScriptError(Exception):
    """An ear returned no usable text, or its key is missing."""


@dataclass
class _CallMeter:
    """Counts gateway tries during one cook's script pass."""

    api_calls: int = 0
    rate_limited_calls: int = 0
    statuses: list[int | None] = field(default_factory=list)

    def record(self, *, status: int | None) -> None:
        self.api_calls += 1
        self.statuses.append(status)
        if status == 429:
            self.rate_limited_calls += 1

    def snapshot(self) -> tuple[int, int, tuple[int | None, ...]]:
        return self.api_calls, self.rate_limited_calls, tuple(self.statuses)


_METER: ContextVar[_CallMeter | None] = ContextVar("script_call_meter", default=None)


@dataclass(frozen=True)
class Script:
    """Spoken words only. A model clock does not belong on this value.

    `parts` is one string per listen clip. `text` is those tiles joined, for a human.
    Align reads `parts`, not the joined string, once that door exists.
    """

    text: str
    parts: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ScriptError("script text is empty")
        tiles = self.parts if self.parts else (self.text,)
        if any(not part.strip() for part in tiles):
            raise ScriptError("a listen tile is empty")
        joined = " ".join(tiles)
        if self.text != joined:
            raise ScriptError("script text is not the listen tiles joined")
        if self.parts != tiles:
            object.__setattr__(self, "parts", tiles)


@dataclass(frozen=True)
class _Ear:
    name: str
    hear: Callable[[Path], str]


def script_from_payload(payload: object) -> Script:
    if not isinstance(payload, dict):
        raise ScriptError("did not return a JSON object")
    text = payload.get("text")
    lines = payload.get("lines")
    if not isinstance(text, str) or not text.strip():
        if isinstance(lines, list):
            parts = [line.strip() for line in lines if isinstance(line, str) and line.strip()]
            text = " ".join(parts)
    if not isinstance(text, str) or not text.strip():
        raise ScriptError("returned no text")
    return Script(text=text.strip())


def write_script(script: Script, destination_dir: Path) -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / "script.json"
    destination.write_text(json.dumps(asdict(script), indent=2) + "\n", encoding="utf-8")
    return destination


def _require_secret(value: str | None, name: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ScriptError(f"{name} is not set")
    return cleaned


def _provider_failure(name: str, detail: str) -> str:
    """One ear failed. The line names that ear and states why."""
    who = name.strip()
    why = detail.strip()
    if not who or not why:
        raise ScriptError("provider fallback without a reason")
    return f"{who} failed: {why}"


def _detail(exc: BaseException) -> str:
    return str(exc).strip() or exc.__class__.__name__


def _call_with_retry(operation: Callable[[], _T]) -> _T:
    """Run one API call. Three staggered retries, then the same error."""
    caught: BaseException | None = None
    for attempt in range(len(_RETRY_WAITS) + 1):
        try:
            return operation()
        except Exception as exc:
            caught = exc
        if attempt == len(_RETRY_WAITS):
            break
        time.sleep(_RETRY_WAITS[attempt])
    assert caught is not None
    raise caught


def _note_call(status: int | None) -> None:
    meter = _METER.get()
    if meter is not None:
        meter.record(status=status)


def _vendor(
    route: str,
    model: str,
    payload: dict[str, object],
    creds: ScriptCredentials,
) -> dict[str, object]:
    def once() -> dict[str, object]:
        try:
            reply = exchange(route, model, payload, creds)
        except GatewayError as exc:
            _note_call(exc.status)
            raise ScriptError(str(exc)) from exc
        _note_call(reply.status)
        if not isinstance(reply.body, dict):
            raise ScriptError("did not return JSON")
        return reply.body

    return _call_with_retry(once)


def _workers_audio_body(clip_path: Path) -> dict[str, object]:
    """The wav or flac, base64, under audio. Clocks are not a field on this body."""
    return {"audio": base64.b64encode(clip_path.read_bytes()).decode("ascii")}


def _text_from_workers_body(body: object) -> str:
    """Words only. word times and WebVTT on the reply are dropped."""
    result = body.get("result") if isinstance(body, dict) else None
    text = result.get("text") if isinstance(result, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise ScriptError("did not return text")
    return text.strip()


def _text_from_workers_ai(clip_path: Path, creds: ScriptCredentials) -> str:
    _require_secret(creds.workers_ai_token, "WHISPER_LARGE_V3_TURBO")
    _require_secret(creds.cloudflare_account_id, "CLOUDFLARE_ACCOUNT_ID")
    body = _vendor("workers_ai", _WORKERS_MODEL, _workers_audio_body(clip_path), creds)
    return _text_from_workers_body(body)


def _text_from_assemblyai(clip_path: Path, creds: ScriptCredentials) -> str:
    _require_secret(creds.assemblyai_api_key, "UNIVERSAL_2")
    uploaded = _vendor(
        "assemblyai_upload",
        "universal-2",
        {"content": clip_path.read_bytes()},
        creds,
    )
    audio_url = uploaded.get("upload_url")
    if not isinstance(audio_url, str) or not audio_url.strip():
        raise ScriptError("upload did not return an audio url")
    started = _vendor(
        "assemblyai_transcript",
        "universal-2",
        {"audio_url": audio_url},
        creds,
    )
    transcript_id = started.get("id")
    if not isinstance(transcript_id, str) or not transcript_id:
        raise ScriptError("transcript did not return an id")
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        body = _vendor(
            "assemblyai_poll",
            "universal-2",
            {"transcript_id": transcript_id},
            creds,
        )
        status = body.get("status")
        if status == "completed":
            text = body.get("text")
            if not isinstance(text, str):
                raise ScriptError("did not return text")
            return text.strip()
        if status == "error":
            message = body.get("error")
            raise ScriptError(str(message or "transcript failed"))
        time.sleep(3)
    raise ScriptError("transcript timed out")


def _reply_failure(finish_reason: str, raw: str) -> str | None:
    """Why this JSON reply cannot be read. None when it can."""
    finish_name = finish_reason.upper()
    if "MAX_TOKENS" in finish_name:
        return "reply was cut off"
    if not raw:
        return "returned no text"
    try:
        payload = json.loads(raw, strict=False)
    except json.JSONDecodeError:
        return "did not return JSON"
    if not isinstance(payload, dict):
        return "did not return a JSON object"
    return None


def _text_from_gemini(clip_path: Path, creds: ScriptCredentials) -> str:
    _require_secret(creds.gemini_api_key, "GEMINI_API_KEY")

    def once() -> str:
        try:
            reply = exchange(
                "gemini_generate",
                "gemini-2.5-flash",
                {
                    "path": str(clip_path),
                    "mime_type": "audio/flac",
                    # Stable prefix first, so Gemini can cache the instruction. The clip is the part that changes.
                    "system_instruction": _PROMPT,
                    "response_mime_type": "application/json",
                    "max_output_tokens": _MAX_OUTPUT_TOKENS,
                },
                creds,
            )
        except GatewayError as exc:
            _note_call(exc.status)
            raise ScriptError(_detail(exc)) from exc
        _note_call(reply.status)
        failure = _reply_failure(reply.finish_reason, reply.text)
        if failure is not None:
            raise ScriptError(failure)
        # A raw newline inside the JSON string is allowed. Strict mode rejects that.
        return script_from_payload(json.loads(reply.text, strict=False)).text

    return _call_with_retry(once)


def _text_from_deepseek(clip_path: Path, creds: ScriptCredentials) -> str:
    _require_secret(creds.deepseek_api_key, "DEEPSEEK")
    parts: list[str] = []
    with tempfile.TemporaryDirectory() as raw_dir:
        for chunk in extract_wav_chunks(clip_path, Path(raw_dir)):
            body = _vendor(
                "deepseek_asr",
                "deepseek",
                {
                    "filename": chunk.name,
                    "audio": chunk.read_bytes(),
                    "content_type": "audio/wav",
                },
                creds,
            )
            text = body.get("text")
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
    return " ".join(parts)


def _ears(creds: ScriptCredentials) -> tuple[_Ear, ...]:
    return (
        _Ear("workers-ai whisper-large-v3-turbo", partial(_text_from_workers_ai, creds=creds)),
        _Ear("assemblyai universal-2", partial(_text_from_assemblyai, creds=creds)),
        _Ear("gemini-2.5-flash", partial(_text_from_gemini, creds=creds)),
        _Ear("deepseek", partial(_text_from_deepseek, creds=creds)),
    )


def _audio_seconds(path: Path) -> float | None:
    """Duration for cost estimates. Unknown stays unknown."""
    try:
        from workshop.probe import read_ffprobe

        report = read_ffprobe(path)
    except Exception:
        return None
    fmt = report.get("format") if isinstance(report, dict) else None
    raw = fmt.get("duration") if isinstance(fmt, dict) else None
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        return None
    if seconds < 0:
        return None
    return seconds


def _attempt_record(
    *,
    clip: str,
    ear: str,
    role: str,
    detail: str,
    before: tuple[int, int, tuple[int | None, ...]],
    after: tuple[int, int, tuple[int | None, ...]],
    audio_seconds: float | None,
) -> dict[str, object]:
    api_calls = after[0] - before[0]
    rate_limited = after[1] - before[1]
    statuses = after[2][len(before[2]) :]
    http_status = next((status for status in reversed(statuses) if status is not None), None)
    billed_amount: float | None = None
    billed_unit: str | None = None
    if ear.startswith("workers-ai"):
        neurons = workers_neurons(audio_seconds)
        if neurons is not None:
            billed_unit = "neurons"
            billed_amount = neurons
    elif ear.startswith("assemblyai") and audio_seconds is not None:
        billed_unit = "audio_seconds"
        billed_amount = audio_seconds
    cost = estimate_script_usd(ear, audio_seconds) if role == "success" or ear.startswith(
        ("workers-ai", "assemblyai")
    ) else None
    if role == "failure" and rate_limited:
        # A 429 did not consume a successful transcription bill.
        cost = 0.0 if ear.startswith("workers-ai") else cost
    return {
        "clip": clip,
        "ear": ear,
        "model": _EAR_MODELS.get(ear, ear),
        "role": role,
        "detail": detail,
        "http_status": http_status,
        "api_calls": api_calls,
        "rate_limited_calls": rate_limited,
        "audio_seconds": audio_seconds,
        "billed_unit": billed_unit,
        "billed_amount": billed_amount,
        "estimated_cost_usd": cost,
    }


def _first_transcript(
    clip_path: Path,
    ears: tuple[_Ear, ...],
    *,
    audio_seconds: float | None,
) -> tuple[str, str, tuple[str, ...], list[dict[str, object]]]:
    """The first ear with words. Every earlier ear is a named reason."""
    reasons: list[str] = []
    attempts: list[dict[str, object]] = []
    meter = _METER.get()
    for ear in ears:
        before = meter.snapshot() if meter is not None else (0, 0, ())
        try:
            text = ear.hear(clip_path)
        except Exception as exc:
            after = meter.snapshot() if meter is not None else before
            detail = _detail(exc)
            reasons.append(_provider_failure(ear.name, detail))
            attempts.append(
                _attempt_record(
                    clip=clip_path.name,
                    ear=ear.name,
                    role="failure",
                    detail=detail,
                    before=before,
                    after=after,
                    audio_seconds=audio_seconds,
                )
            )
            continue
        after = meter.snapshot() if meter is not None else before
        if not text.strip():
            detail = "returned no text"
            reasons.append(_provider_failure(ear.name, detail))
            attempts.append(
                _attempt_record(
                    clip=clip_path.name,
                    ear=ear.name,
                    role="failure",
                    detail=detail,
                    before=before,
                    after=after,
                    audio_seconds=audio_seconds,
                )
            )
            continue
        attempts.append(
            _attempt_record(
                clip=clip_path.name,
                ear=ear.name,
                role="success",
                detail="returned words",
                before=before,
                after=after,
                audio_seconds=audio_seconds,
            )
        )
        return text.strip(), ear.name, tuple(reasons), attempts
    if not reasons:
        raise ScriptError("provider fallback without a reason")
    raise ScriptError("; ".join(reasons))


def _write_script_telemetry(
    destination_dir: Path,
    *,
    tiles: list[dict[str, object]],
    attempts: list[dict[str, object]],
    meter: _CallMeter,
) -> Path:
    success_ears: dict[str, int] = {}
    failure_ears: dict[str, int] = {}
    estimated = 0.0
    known_cost = False
    for attempt in attempts:
        ear = str(attempt["ear"])
        if attempt["role"] == "success":
            success_ears[ear] = success_ears.get(ear, 0) + 1
        else:
            failure_ears[ear] = failure_ears.get(ear, 0) + 1
        cost = attempt.get("estimated_cost_usd")
        if isinstance(cost, (int, float)):
            estimated += float(cost)
            known_cost = True
    payload = {
        "kind": "script_telemetry",
        "tiles": tiles,
        "attempts": attempts,
        "summary": {
            "api_calls": meter.api_calls,
            "rate_limited_calls": meter.rate_limited_calls,
            "success_ears": success_ears,
            "failure_ears": failure_ears,
            "estimated_cost_usd": round(estimated, 6) if known_cost else None,
        },
    }
    destination_dir.mkdir(parents=True, exist_ok=True)
    path = destination_dir / "script_telemetry.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def script_from_clips(
    clip_paths: list[Path],
    destination_dir: Path,
    creds: ScriptCredentials,
) -> Script:
    if not clip_paths:
        raise ScriptError("listen clips missing")
    ears = _ears(creds)
    parts: list[str] = []
    reasons: list[str] = []
    tiles: list[dict[str, object]] = []
    attempts: list[dict[str, object]] = []
    meter = _CallMeter()
    token = _METER.set(meter)
    try:
        for clip_path in clip_paths:
            seconds = _audio_seconds(clip_path)
            text, winner, skipped, tile_attempts = _first_transcript(
                clip_path,
                ears,
                audio_seconds=seconds,
            )
            reasons.extend(f"{clip_path.name}: {item}" for item in skipped)
            parts.append(text)
            attempts.extend(tile_attempts)
            tiles.append(
                {
                    "clip": clip_path.name,
                    "winner": winner,
                    "model": _EAR_MODELS.get(winner, winner),
                    "audio_seconds": seconds,
                    "fallback": list(skipped),
                }
            )
    finally:
        _METER.reset(token)
    script_body = Script(text=" ".join(parts), parts=tuple(parts))
    write_script(script_body, destination_dir)
    _write_script_telemetry(destination_dir, tiles=tiles, attempts=attempts, meter=meter)
    if reasons:
        (destination_dir / "fallback.txt").write_text(
            "\n".join(reasons) + "\n",
            encoding="utf-8",
        )
    return script_body
