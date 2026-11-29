"""The words of one listen clip. No clocks. Keys stay in the environment, never logged.

Four ears, in order. Workers AI hears first. The first one that returns words is the transcript.
A time on a model reply is discarded. The aligner owns the clock.
Each ear that fails must give a reason. The reason names that ear.
An API call is tried once, then three more times. The waits are 1s, 2s, and 4s.
After those retries the next ear hears the clip.
DeepSeek is the last ear. It hears short wav pieces, not the ten-minute flac.
"""

import base64
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TypeVar

import httpx
from google import genai
from google.genai import types

import envfile

envfile.load_env()

from workshop.prepare import extract_wav_chunks

_PROMPT = (
    "Transcribe only the spoken words in this audio. "
    'Return JSON with one key "text" (a single string of the speech). '
    "Do not include timestamps, speakers, labels, or commentary."
)
_GENERATE_TIMEOUT_MS = 10 * 60 * 1000
# A 10-minute listen clip is one JSON string. The model ceiling keeps that string from being cut off.
_MAX_OUTPUT_TOKENS = 65_536
_DEEPSEEK_ASR = "https://api.deepseek.com/v1/tools/asr"
_ASSEMBLYAI = "https://api.assemblyai.com/v2"
_WORKERS_AI_WHISPER = (
    "https://api.cloudflare.com/client/v4/accounts/{account_id}"
    "/ai/run/@cf/openai/whisper-large-v3-turbo"
)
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


def _env_key(name: str) -> str:
    key = os.environ.get(name, "").strip()
    if not key and name == "DEEPSEEK":
        key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise ScriptError(f"{name} is not set")
    return key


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


def _request(method: str, url: str, **kwargs: object) -> httpx.Response:
    def once() -> httpx.Response:
        response = httpx.request(method, url, **kwargs)
        if response.status_code != 200:
            raise ScriptError(_http_failure(response))
        return response

    return _call_with_retry(once)


def _http_failure(response: httpx.Response) -> str:
    detail = ""
    try:
        body = response.json()
    except Exception:
        body = None
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            detail = str(err.get("message") or "")
        elif isinstance(err, str):
            detail = err
        errors = body.get("errors")
        if not detail and isinstance(errors, list) and errors and isinstance(errors[0], dict):
            detail = str(errors[0].get("message") or "")
    detail = " ".join(detail.split())
    if len(detail) > 300:
        detail = detail[:300]
    if detail:
        return f"request failed: {response.status_code} {detail}"
    return f"request failed: {response.status_code}"


def _workers_audio_body(clip_path: Path) -> dict[str, str]:
    """The wav or flac, base64, under audio. Clocks are not a field on this body."""
    return {"audio": base64.b64encode(clip_path.read_bytes()).decode("ascii")}


def _text_from_workers_body(body: object) -> str:
    """Words only. word times and WebVTT on the reply are dropped."""
    result = body.get("result") if isinstance(body, dict) else None
    text = result.get("text") if isinstance(result, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise ScriptError("did not return text")
    return text.strip()


def _text_from_workers_ai(clip_path: Path) -> str:
    token = _env_key("WHISPER_LARGE_V3_TURBO")
    account_id = _env_key("CLOUDFLARE_ACCOUNT_ID")
    response = _request(
        "POST",
        _WORKERS_AI_WHISPER.format(account_id=account_id),
        headers={"Authorization": f"Bearer {token}"},
        json=_workers_audio_body(clip_path),
        timeout=600.0,
    )
    return _text_from_workers_body(response.json())


def _text_from_assemblyai(clip_path: Path) -> str:
    key = _env_key("UNIVERSAL_2")
    headers = {"authorization": key}
    with clip_path.open("rb") as handle:
        uploaded = _request(
            "POST",
            f"{_ASSEMBLYAI}/upload",
            headers=headers,
            content=handle.read(),
            timeout=600.0,
        )
    try:
        audio_url = uploaded.json().get("upload_url")
    except Exception as exc:
        raise ScriptError("upload did not return an audio url") from exc
    if not isinstance(audio_url, str) or not audio_url.strip():
        raise ScriptError("upload did not return an audio url")
    started = _request(
        "POST",
        f"{_ASSEMBLYAI}/transcript",
        headers={**headers, "content-type": "application/json"},
        json={"audio_url": audio_url, "speech_models": ["universal-2"]},
        timeout=60.0,
    )
    transcript_id = started.json().get("id")
    if not isinstance(transcript_id, str) or not transcript_id:
        raise ScriptError("transcript did not return an id")
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        polled = _request(
            "GET",
            f"{_ASSEMBLYAI}/transcript/{transcript_id}",
            headers=headers,
            timeout=60.0,
        )
        body = polled.json()
        status = body.get("status") if isinstance(body, dict) else None
        if status == "completed":
            text = body.get("text") if isinstance(body, dict) else None
            if not isinstance(text, str):
                raise ScriptError("did not return text")
            return text.strip()
        if status == "error":
            message = body.get("error") if isinstance(body, dict) else None
            raise ScriptError(str(message or "transcript failed"))
        time.sleep(3)
    raise ScriptError("transcript timed out")


def _gemini_client() -> genai.Client:
    _env_key("GEMINI_API_KEY")
    # JSON response mode is served on v1beta. v1 rejects response_mime_type.
    return genai.Client(
        http_options=types.HttpOptions(
            api_version="v1beta",
            timeout=_GENERATE_TIMEOUT_MS,
        )
    )


def _delete_uploaded(client: genai.Client, uploaded: types.File | None) -> None:
    if uploaded is None or not uploaded.name:
        return
    try:
        client.files.delete(name=uploaded.name)
    except Exception:
        return


def _reply_failure(response: object, raw: str) -> str | None:
    """Why this JSON reply cannot be read. None when it can."""
    candidates = getattr(response, "candidates", None) or []
    finish_name = ""
    if candidates:
        finish = getattr(candidates[0], "finish_reason", None)
        finish_name = (getattr(finish, "name", None) or str(finish or "")).upper()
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


def _text_from_gemini(clip_path: Path) -> str:
    client = _gemini_client()

    def once() -> str:
        uploaded = None
        try:
            uploaded = client.files.upload(
                file=str(clip_path),
                config=types.UploadFileConfig(mime_type="audio/flac"),
            )
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=[uploaded],
                config=types.GenerateContentConfig(
                    # Stable prefix first, so Gemini can cache the instruction. The clip is the part that changes.
                    system_instruction=_PROMPT,
                    response_mime_type="application/json",
                    max_output_tokens=_MAX_OUTPUT_TOKENS,
                ),
            )
        except ScriptError:
            raise
        except Exception as exc:
            raise ScriptError(_detail(exc)) from exc
        finally:
            _delete_uploaded(client, uploaded)
        raw = (response.text or "").strip()
        failure = _reply_failure(response, raw)
        if failure is not None:
            raise ScriptError(failure)
        # A raw newline inside the JSON string is allowed. Strict mode rejects that.
        return script_from_payload(json.loads(raw, strict=False)).text

    return _call_with_retry(once)


def _text_from_deepseek(clip_path: Path) -> str:
    key = _env_key("DEEPSEEK")
    parts: list[str] = []
    with tempfile.TemporaryDirectory() as raw_dir:
        for chunk in extract_wav_chunks(clip_path, Path(raw_dir)):
            with chunk.open("rb") as handle:
                audio = handle.read()
            response = _request(
                "POST",
                _DEEPSEEK_ASR,
                headers={"Authorization": f"Bearer {key}"},
                files={"file": (chunk.name, audio, "audio/wav")},
                timeout=600.0,
            )
            body = response.json()
            text = body.get("text") if isinstance(body, dict) else None
            if isinstance(text, str) and text.strip():
                parts.append(text.strip())
    return " ".join(parts)


def _ears() -> tuple[_Ear, ...]:
    return (
        _Ear("workers-ai whisper-large-v3-turbo", _text_from_workers_ai),
        _Ear("assemblyai universal-2", _text_from_assemblyai),
        _Ear("gemini-2.5-flash", _text_from_gemini),
        _Ear("deepseek", _text_from_deepseek),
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


def script_from_clips(clip_paths: list[Path], destination_dir: Path) -> Script:
    if not clip_paths:
        raise ScriptError("listen clips missing")
    ears = _ears()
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
