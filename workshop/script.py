"""Gemini owns the words. No clocks. Key from GEMINI_API_KEY, never logged.

Listen clips are uploaded through the Files API. Do not from_bytes a whole show.
"""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

from google import genai
from google.genai import types

_PROMPT = (
    "Transcribe only the spoken words in this audio. "
    'Return JSON with one key "text" (a single string of the speech). '
    "Do not include timestamps, speakers, labels, or commentary."
)
_GENERATE_TIMEOUT_MS = 10 * 60 * 1000


class ScriptError(Exception):
    """Gemini returned no usable text, or the key is missing."""


@dataclass(frozen=True)
class Script:
    text: str

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ScriptError("script text is empty")


def script_from_payload(payload: object) -> Script:
    if not isinstance(payload, dict):
        raise ScriptError("gemini did not return a JSON object")
    text = payload.get("text")
    lines = payload.get("lines")
    if not isinstance(text, str) or not text.strip():
        if isinstance(lines, list):
            parts = [line.strip() for line in lines if isinstance(line, str) and line.strip()]
            text = " ".join(parts)
    if not isinstance(text, str) or not text.strip():
        raise ScriptError("gemini returned no text")
    return Script(text=text.strip())


def write_script(script: Script, destination_dir: Path) -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / "script.json"
    destination.write_text(json.dumps(asdict(script), indent=2) + "\n", encoding="utf-8")
    return destination


def _client() -> genai.Client:
    if not os.environ.get("GEMINI_API_KEY"):
        raise ScriptError("GEMINI_API_KEY is not set")
    return genai.Client(http_options=types.HttpOptions(timeout=_GENERATE_TIMEOUT_MS))


def _delete_uploaded(client: genai.Client, uploaded: types.File | None) -> None:
    if uploaded is None or not uploaded.name:
        return
    try:
        client.files.delete(name=uploaded.name)
    except Exception:
        return


def _text_from_clip(client: genai.Client, clip_path: Path) -> str:
    uploaded = None
    try:
        uploaded = client.files.upload(
            file=str(clip_path),
            config=types.UploadFileConfig(mime_type="audio/flac"),
        )
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[uploaded, _PROMPT],
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
    except Exception as exc:
        raise ScriptError("gemini request failed") from exc
    finally:
        _delete_uploaded(client, uploaded)
    raw = (response.text or "").strip()
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ScriptError("gemini did not return JSON") from exc
    if not isinstance(payload, dict):
        raise ScriptError("gemini did not return a JSON object")
    try:
        return script_from_payload(payload).text
    except ScriptError:
        return ""


def script_from_clips(clip_paths: list[Path], destination_dir: Path) -> Script:
    if not clip_paths:
        raise ScriptError("listen clips missing")
    client = _client()
    parts: list[str] = []
    for clip_path in clip_paths:
        chunk = _text_from_clip(client, clip_path)
        if chunk:
            parts.append(chunk)
    if not parts:
        raise ScriptError("gemini returned no text")
    script = Script(text=" ".join(parts))
    write_script(script, destination_dir)
    return script
