"""Script provider. The words of one listen clip. No clocks. Credentials are injected, never logged.

Four ears, in order. Workers AI hears first. The first one that returns words is the transcript.
A time on a model reply is discarded. The aligner owns the clock.
Each ear that fails must give a reason. The reason names that ear.
An API call is tried once, then three more times. The waits are 1s, 2s, and 4s.
After those retries the next ear hears the clip.
DeepSeek is the last ear. It hears short wav pieces, not the ten-minute flac.
"""

import base64
import json
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from typing import TypeVar

from aigateway import GatewayError, exchange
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


class ScriptError(Exception):
    """An ear returned no usable text, or its key is missing."""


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
            raise ScriptError(str(exc)) from exc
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
            raise ScriptError(_detail(exc)) from exc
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


def _first_transcript(clip_path: Path, ears: tuple[_Ear, ...]) -> tuple[str, tuple[str, ...]]:
    """The first ear with words. Every earlier ear is a named reason."""
    reasons: list[str] = []
    for ear in ears:
        try:
            text = ear.hear(clip_path)
        except Exception as exc:
            reasons.append(_provider_failure(ear.name, _detail(exc)))
            continue
        if not text.strip():
            reasons.append(_provider_failure(ear.name, "returned no text"))
            continue
        return text.strip(), tuple(reasons)
    if not reasons:
        raise ScriptError("provider fallback without a reason")
    raise ScriptError("; ".join(reasons))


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
    for clip_path in clip_paths:
        text, skipped = _first_transcript(clip_path, ears)
        reasons.extend(f"{clip_path.name}: {item}" for item in skipped)
        parts.append(text)
    tiles = tuple(parts)
    script = Script(text=" ".join(tiles), parts=tiles)
    write_script(script, destination_dir)
    if reasons:
        (destination_dir / "fallback.txt").write_text(
            "\n".join(reasons) + "\n",
            encoding="utf-8",
        )
    return script
