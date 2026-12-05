"""Stage 4.5, proof 2: each word-script ear reaches its vendor only through the gateway.

`test_script.py` swaps whole ears for fakes. These tests keep the ears real and fake only
the wire (`aigateway.routes.httpx.request`), so a provider that built its own client or skipped
the scoped credential would fail here.
"""

import base64
from pathlib import Path

import pytest

from config.credentials import ScriptCredentials
from workshop.script import (
    _text_from_assemblyai,
    _text_from_deepseek,
    _text_from_gemini,
    _text_from_workers_ai,
)


class _Reply:
    def __init__(self, body: dict[str, object], status_code: int = 200) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> dict[str, object]:
        return self._body


def test_the_workers_ear_posts_audio_to_the_account_with_the_scoped_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = tmp_path / "listen.flac"
    clip.write_bytes(b"audio-bytes")
    seen: dict[str, object] = {}

    def fake_request(method: str, url: str, **kwargs: object) -> _Reply:
        seen.update(method=method, url=url, **kwargs)
        return _Reply({"result": {"text": " hello there ", "words": [{"start": 1.0}]}})

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    text = _text_from_workers_ai(
        clip,
        ScriptCredentials(workers_ai_token="wk-token", cloudflare_account_id="acct-9"),
    )

    assert text == "hello there"
    assert seen["method"] == "POST"
    assert seen["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/acct-9"
        "/ai/run/@cf/openai/whisper-large-v3-turbo"
    )
    assert seen["headers"] == {"Authorization": "Bearer wk-token"}
    assert seen["json"] == {"audio": base64.b64encode(b"audio-bytes").decode("ascii")}


def test_the_assemblyai_ear_uploads_starts_and_polls_through_the_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = tmp_path / "listen.flac"
    clip.write_bytes(b"audio-bytes")
    calls: list[tuple[str, str, dict[str, object]]] = []

    def fake_request(method: str, url: str, **kwargs: object) -> _Reply:
        calls.append((method, url, kwargs))
        if url.endswith("/upload"):
            return _Reply({"upload_url": "https://cdn.example/u/1"})
        if url.endswith("/transcript"):
            return _Reply({"id": "tr-1"})
        return _Reply({"status": "completed", "text": " the words "})

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    text = _text_from_assemblyai(clip, ScriptCredentials(assemblyai_api_key="aai-key"))

    assert text == "the words"
    assert [(method, url) for method, url, _ in calls] == [
        ("POST", "https://api.assemblyai.com/v2/upload"),
        ("POST", "https://api.assemblyai.com/v2/transcript"),
        ("GET", "https://api.assemblyai.com/v2/transcript/tr-1"),
    ]
    assert all(kwargs["headers"] == {"authorization": "aai-key"} for _, _, kwargs in calls)
    assert calls[0][2]["content"] == b"audio-bytes"
    assert calls[1][2]["json"] == {
        "audio_url": "https://cdn.example/u/1",
        "speech_models": ["universal-2"],
    }


def test_the_deepseek_ear_sends_each_wav_piece_through_the_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = tmp_path / "listen.flac"
    clip.write_bytes(b"flac")
    pieces: list[tuple[str, bytes]] = []

    def fake_chunks(_clip: Path, scratch: Path) -> list[Path]:
        made = []
        for index in range(2):
            piece = scratch / f"piece-{index}.wav"
            piece.write_bytes(b"wav-%d" % index)
            made.append(piece)
        return made

    seen_headers: list[object] = []

    def fake_request(_method: str, url: str, **kwargs: object) -> _Reply:
        assert url == "https://api.deepseek.com/v1/tools/asr"
        seen_headers.append(kwargs["headers"])
        name, audio, content_type = kwargs["files"]["file"]
        assert content_type == "audio/wav"
        pieces.append((name, audio))
        return _Reply({"text": f"said {name}"})

    monkeypatch.setattr("workshop.script.extract_wav_chunks", fake_chunks)
    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    text = _text_from_deepseek(clip, ScriptCredentials(deepseek_api_key="ds-key"))

    assert pieces == [("piece-0.wav", b"wav-0"), ("piece-1.wav", b"wav-1")]
    assert text == "said piece-0.wav said piece-1.wav"
    assert seen_headers == [{"Authorization": "Bearer ds-key"}] * 2


def test_the_gemini_ear_uploads_generates_and_deletes_through_the_gateway(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = tmp_path / "listen.flac"
    clip.write_bytes(b"flac-bytes")
    seen: dict[str, object] = {}
    deleted: list[str] = []

    class _Uploaded:
        name = "files/listen-1"

    class _Files:
        def upload(self, *, file: str, config: object) -> _Uploaded:
            seen["file"] = file
            seen["mime_type"] = getattr(config, "mime_type", None)
            return _Uploaded()

        def delete(self, *, name: str) -> None:
            deleted.append(name)

    class _Reply:
        text = '{"text": "spoken from gemini", "words": [{"start": 1.0}]}'
        candidates = [type("C", (), {"finish_reason": "STOP"})()]

    class _Models:
        def generate_content(self, *, model: str, contents: object, config: object) -> _Reply:
            seen["model"] = model
            seen["contents"] = contents
            seen["instruction"] = getattr(config, "system_instruction", None)
            return _Reply()

    def fake_client(**kwargs: object) -> object:
        seen["api_key"] = kwargs["api_key"]
        return type("Client", (), {"files": _Files(), "models": _Models()})()

    monkeypatch.setattr("aigateway.gemini.genai.Client", fake_client)
    text = _text_from_gemini(clip, ScriptCredentials(gemini_api_key="gem-key"))

    assert text == "spoken from gemini"
    assert seen["api_key"] == "gem-key"
    assert seen["file"] == str(clip)
    assert seen["mime_type"] == "audio/flac"
    assert seen["model"] == "gemini-2.5-flash"
    assert isinstance(seen["instruction"], str) and "timestamps" in seen["instruction"].lower()
    assert deleted == ["files/listen-1"]

