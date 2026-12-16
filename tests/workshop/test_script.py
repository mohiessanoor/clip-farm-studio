"""The first ear that returns words wins. A failure names that ear."""

import base64
from pathlib import Path

import pytest

from config.credentials import ScriptCredentials
from workshop.script import (
    Script,
    ScriptError,
    _RETRY_WAITS,
    _Ear,
    _call_with_retry,
    _ears,
    _first_transcript,
    _provider_failure,
    _reply_failure,
    _text_from_assemblyai,
    _text_from_workers_ai,
    _text_from_workers_body,
    _workers_audio_body,
    script_from_payload,
)


def test_the_ears_are_in_order() -> None:
    assert tuple(ear.name for ear in _ears(ScriptCredentials(gemini_api_key="test"))) == (
        "workers-ai whisper-large-v3-turbo",
        "assemblyai universal-2",
        "gemini-2.5-flash",
        "deepseek",
    )


def test_a_blank_reason_is_refused() -> None:
    with pytest.raises(ScriptError, match="without a reason"):
        _provider_failure("gemini-2.5-flash", "  ")


def test_a_failure_names_the_ear_that_failed() -> None:
    stated = _provider_failure("assemblyai universal-2", "request failed: 429")
    assert stated == "assemblyai universal-2 failed: request failed: 429"


def test_a_token_limit_is_a_cut_off_reply() -> None:
    assert _reply_failure("MAX_TOKENS", '{"text": "words"}') == "reply was cut off"


def test_an_unfinished_string_is_not_json() -> None:
    body = '{\n  "text": "words'
    assert _reply_failure("STOP", body) == "did not return JSON"


def test_a_raw_newline_inside_a_finished_string_can_be_read() -> None:
    assert _reply_failure("STOP", '{"text": "one\ntwo"}') is None


def test_workers_ai_sends_the_file_as_base64_audio(tmp_path: Path) -> None:
    clip = tmp_path / "clip.flac"
    clip.write_bytes(b"flac-bytes")
    body = _workers_audio_body(clip)
    assert set(body) == {"audio"}
    assert base64.b64decode(body["audio"]) == b"flac-bytes"


def test_a_workers_ai_clock_does_not_enter_the_text() -> None:
    text = _text_from_workers_body(
        {
            "success": True,
            "result": {
                "text": "spoken words",
                "words": [{"word": "spoken", "start": 0.0, "end": 0.4}],
                "vtt": "WEBVTT\n",
                "word_count": 2,
            },
        }
    )
    assert text == "spoken words"


def test_assemblyai_reads_universal_2(tmp_path: Path) -> None:
    clip = tmp_path / "clip.flac"
    clip.write_bytes(b"flac")
    with pytest.raises(ScriptError, match="UNIVERSAL_2 is not set"):
        _text_from_assemblyai(clip, ScriptCredentials(gemini_api_key="other-ear"))


def test_workers_ai_refuses_to_hear_without_its_key(tmp_path: Path) -> None:
    clip = tmp_path / "clip.flac"
    clip.write_bytes(b"flac")
    with pytest.raises(ScriptError, match="WHISPER_LARGE_V3_TURBO is not set"):
        _text_from_workers_ai(clip, ScriptCredentials(gemini_api_key="other-ear"))


def test_a_provider_clock_does_not_enter_the_script() -> None:
    script = script_from_payload(
        {
            "text": "spoken words",
            "words": [{"text": "spoken", "start": 1.0, "end": 2.0}],
            "duration_ms": 5000,
        }
    )
    assert script.text == "spoken words"
    assert script.parts == ("spoken words",)
    assert set(script.__dataclass_fields__) == {"text", "parts"}


def test_listen_tiles_stay_separate() -> None:
    script = Script(text="hello world", parts=("hello", "world"))
    assert script.parts == ("hello", "world")
    assert script.text == "hello world"


def test_joined_text_that_is_not_the_tiles_is_refused() -> None:
    with pytest.raises(ScriptError, match="listen tiles"):
        Script(text="nope", parts=("hello", "world"))


def test_an_api_call_retries_three_times_then_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr("workshop.script.time.sleep", waits.append)
    calls = {"n": 0}

    def fail() -> str:
        calls["n"] += 1
        raise ScriptError("request failed: 503")

    with pytest.raises(ScriptError, match="503"):
        _call_with_retry(fail)
    assert calls["n"] == 1 + len(_RETRY_WAITS)
    assert tuple(waits) == _RETRY_WAITS


def test_a_retry_stops_when_the_call_returns_words(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    monkeypatch.setattr("workshop.script.time.sleep", waits.append)
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise ScriptError("request failed: 429")
        return "spoken words"

    assert _call_with_retry(flaky) == "spoken words"
    assert calls["n"] == 3
    assert tuple(waits) == _RETRY_WAITS[:2]


def test_the_next_ear_runs_after_a_named_failure(tmp_path: Path) -> None:
    clip = tmp_path / "clip_000.flac"
    clip.write_bytes(b"flac")

    def fail(path: Path) -> str:
        raise ScriptError("quota")

    def succeed(path: Path) -> str:
        return "spoken words"

    text, winner, reasons, attempts = _first_transcript(
        clip,
        (
            _Ear("workers-ai whisper-large-v3-turbo", fail),
            _Ear("assemblyai universal-2", succeed),
            _Ear("deepseek", lambda path: "should not run"),
        ),
        audio_seconds=60.0,
    )
    assert text == "spoken words"
    assert winner == "assemblyai universal-2"
    assert reasons == ("workers-ai whisper-large-v3-turbo failed: quota",)
    assert [row["role"] for row in attempts] == ["failure", "success"]
    assert attempts[0]["ear"] == "workers-ai whisper-large-v3-turbo"
    assert attempts[1]["ear"] == "assemblyai universal-2"
