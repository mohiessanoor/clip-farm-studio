"""Semantic passages are text. Transcript words own the clocks."""

import pytest

from domain.signal import SignalKind
from workshop.gemini_batch import GeminiBatchError
from workshop.semantic import (
    SEMANTIC_FALLBACK_MODEL,
    SEMANTIC_MODEL,
    SemanticError,
    semantic_from_transcript,
    semantic_request,
    semantic_signals,
)
from workshop.transcript import Transcript, Word


def _transcript(*pairs: tuple[str, float, float]) -> Transcript:
    return Transcript(
        words=tuple(Word(start, end, text) for text, start, end in pairs),
        language="en",
    )


def test_a_passage_takes_clocks_from_the_transcript() -> None:
    transcript = _transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9), ("today", 1.0, 1.4))
    signals = semantic_signals(
        "job-semantic-1",
        transcript,
        {"passages": [{"text": "hello world", "start": 99.0, "end": 100.0}]},
    )
    assert len(signals) == 1
    assert signals[0].job_id == "job-semantic-1"
    assert signals[0].kind is SignalKind.SEMANTIC
    assert signals[0].start == 0.0
    assert signals[0].end == 0.9
    assert signals[0].score == 1.0
    assert signals[0].metadata["passage"] == "hello world"


def test_a_stated_score_is_kept() -> None:
    transcript = _transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9))
    signals = semantic_signals(
        "job-semantic-1",
        transcript,
        {"passages": [{"text": "world", "score": 0.4}]},
    )
    assert signals[0].start == 0.4
    assert signals[0].end == 0.9
    assert signals[0].score == 0.4


def test_a_repeated_passage_marks_every_clock() -> None:
    transcript = _transcript(
        ("Let's", 0.0, 0.3),
        ("do", 0.3, 0.5),
        ("it.", 0.5, 0.8),
        ("later", 10.0, 10.4),
        ("Let's", 70.0, 70.3),
        ("do", 70.3, 70.5),
        ("it.", 70.5, 70.8),
    )
    signals = semantic_signals(
        "job-semantic-1",
        transcript,
        {"passages": [{"text": "Let's do it.", "score": 0.7}]},
    )
    assert [(signal.start, signal.end, signal.score) for signal in signals] == [
        (0.0, 0.8, 0.7),
        (70.0, 70.8, 0.7),
    ]
    assert signals[0].metadata["passage"] == "Let's do it."
    assert signals[1].metadata["passage"] == "Let's do it."


def test_an_unmatched_passage_is_dropped() -> None:
    transcript = _transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9))
    signals = semantic_signals(
        "job-semantic-1",
        transcript,
        {"passages": [{"text": "goodbye"}]},
    )
    assert signals == ()


def test_a_payload_that_is_not_passages_is_refused() -> None:
    transcript = _transcript(("hello", 0.0, 0.4))
    with pytest.raises(SemanticError, match="semantic payload is not passages"):
        semantic_signals("job-semantic-1", transcript, {"text": "hello"})


def test_the_instruction_comes_before_the_transcript() -> None:
    request = semantic_request(_transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9)))
    assert request["contents"][0]["parts"][0]["text"] == "hello world"
    assert "timestamps" in request["config"]["system_instruction"].lower()
    assert request["config"]["response_mime_type"] == "application/json"


def test_the_preferred_model_is_gemini_flash_lite() -> None:
    assert SEMANTIC_MODEL == "gemini-3.1-flash-lite"
    assert SEMANTIC_FALLBACK_MODEL == "deepseek-flash"


def test_a_missing_gemini_key_falls_through_to_deepseek(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(SemanticError, match="DEEPSEEK is not set"):
        semantic_from_transcript("job-semantic-1", _transcript(("hello", 0.0, 0.4)))


def test_a_batch_reply_becomes_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}
    transcript = _transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9))

    class _State:
        name = "JOB_STATE_SUCCEEDED"

    class _Job:
        name = "batches/1"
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
                                {
                                    "text": '{"passages": [{"text": "hello world", "start": 99}]}'
                                },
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
    monkeypatch.setattr(
        "workshop.gemini_batch._gemini_client",
        lambda: type("Client", (), {"batches": _Batches()})(),
    )
    signals = semantic_from_transcript("job-semantic-1", transcript)
    assert seen["model"] == "gemini-3.1-flash-lite"
    assert seen["src"][0]["contents"][0]["parts"][0]["text"] == "hello world"
    assert len(signals) == 1
    assert signals[0].start == 0.0
    assert signals[0].end == 0.9


def test_a_busy_gemini_call_uses_deepseek(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}
    transcript = _transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9))

    def busy_batch(_model: str, _request: dict[str, object]) -> object:
        raise GeminiBatchError("gemini-3.1-flash-lite failed: 429 RESOURCE_EXHAUSTED")

    def fake_post(url: str, **kwargs: object):
        seen["url"] = url
        seen["json"] = kwargs["json"]
        seen["headers"] = kwargs["headers"]

        class _Response:
            status_code = 200

            def json(self) -> dict:
                return {
                    "choices": [
                        {
                            "message": {
                                "content": '{"passages": [{"text": "hello world", "start": 12}]}'
                            }
                        }
                    ]
                }

        return _Response()

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("DEEPSEEK", "deepseek-test")
    monkeypatch.setattr("workshop.semantic.json_from_batch", busy_batch)
    monkeypatch.setattr("workshop.semantic.httpx.post", fake_post)
    signals = semantic_from_transcript("job-semantic-1", transcript)
    assert seen["url"] == "https://api.deepseek.com/v1/chat/completions"
    body = seen["json"]
    assert body["model"] == "deepseek-flash"
    assert body["messages"][0]["role"] == "system"
    assert "timestamps" in body["messages"][0]["content"].lower()
    assert body["messages"][1]["content"] == "hello world"
    assert seen["headers"]["Authorization"] == "Bearer deepseek-test"
    assert len(signals) == 1
    assert signals[0].start == 0.0
    assert signals[0].end == 0.9

