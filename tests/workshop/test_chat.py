"""Chat peaks are a time and a strength. The peak does not name a word span."""

from pathlib import Path

import pytest

from domain.signal import SignalKind
from workshop.chat import (
    CHAT_FALLBACK_MODEL,
    CHAT_MODEL,
    ChatError,
    chat_from_log,
    chat_request,
    chat_signals,
    read_chat_log,
)


def test_a_peak_uses_the_stated_time() -> None:
    signals = chat_signals(
        "job-chat-1",
        {"peaks": [{"time": 70.0, "score": 0.8, "start": 1.0, "end": 99.0, "text": "lol"}]},
    )
    assert len(signals) == 1
    assert signals[0].job_id == "job-chat-1"
    assert signals[0].kind is SignalKind.CHAT
    assert signals[0].start == 70.0
    assert signals[0].end == 71.0
    assert signals[0].score == 0.8
    assert "lol" not in (signals[0].metadata or {})


def test_a_missing_score_is_one() -> None:
    signals = chat_signals("job-chat-1", {"peaks": [{"time": 12.5}]})
    assert signals[0].score == 1.0
    assert signals[0].start == 12.5
    assert signals[0].end == 13.5


def test_a_payload_that_is_not_peaks_is_refused() -> None:
    with pytest.raises(ChatError, match="chat payload is not peaks"):
        chat_signals("job-chat-1", {"passages": []})


def test_read_chat_log_uses_chat_json_beside_the_file(tmp_path: Path) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    (tmp_path / "chat.json").write_text("viewer: Pog", encoding="utf-8")
    assert read_chat_log(media) == "viewer: Pog"


def test_read_chat_log_is_empty_when_missing(tmp_path: Path) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    assert read_chat_log(media) == ""


def test_read_chat_log_prefers_the_tray(tmp_path: Path) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    (tmp_path / "chat.json").write_text("beside", encoding="utf-8")
    tray = tmp_path / "tray"
    tray.mkdir()
    (tray / "chat.json").write_text("in-tray", encoding="utf-8")
    assert read_chat_log(media, tray) == "in-tray"


def test_an_empty_log_emits_no_signals() -> None:
    assert chat_from_log("job-chat-1", "") == ()
    assert chat_from_log("job-chat-1", "   ") == ()


def test_chat_prefers_deepseek_then_gemini() -> None:
    assert CHAT_MODEL == "deepseek-flash"
    assert CHAT_FALLBACK_MODEL == "gemini-2.5-flash-lite"


def test_the_instruction_comes_before_the_log() -> None:
    request = chat_request("viewer: Pog\nviewer: fire")
    assert request["messages"][0]["role"] == "system"
    assert "peaks" in request["messages"][0]["content"].lower()
    assert request["messages"][1]["content"] == "viewer: Pog\nviewer: fire"


def test_a_busy_deepseek_call_uses_gemini(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def busy_deepseek(_log: str) -> object:
        raise ChatError("deepseek-flash failed: 429")

    class _State:
        name = "JOB_STATE_SUCCEEDED"

    class _Job:
        name = "batches/chat-1"
        state = _State()
        dest = type(
            "Dest",
            (),
            {
                "inlined_responses": [
                    type(
                        "Inline",
                        (),
                        {
                            "response": type(
                                "Reply",
                                (),
                                {"text": '{"peaks": [{"time": 70, "score": 0.5}]}'},
                            )(),
                            "error": None,
                        },
                    )()
                ]
            },
        )()

    class _Batches:
        def create(self, model: str, src: object, config: object = None) -> _Job:
            seen["model"] = model
            seen["src"] = src
            return _Job()

        def get(self, name: str) -> _Job:
            return _Job()

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr("workshop.chat._payload_from_deepseek", busy_deepseek)
    monkeypatch.setattr(
        "workshop.gemini_batch._gemini_client",
        lambda: type("Client", (), {"batches": _Batches()})(),
    )
    signals = chat_from_log("job-chat-1", "viewer: Pog")
    assert seen["model"] == "gemini-2.5-flash-lite"
    assert seen["src"][0]["contents"][0]["parts"][0]["text"] == "viewer: Pog"
    assert len(signals) == 1
    assert signals[0].kind is SignalKind.CHAT
    assert signals[0].start == 70.0
    assert signals[0].score == 0.5
