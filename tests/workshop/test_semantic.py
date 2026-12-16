"""Semantic passages are text. Transcript words own the clocks."""

import pytest

from config.credentials import SemanticCredentials
from domain.signal import SignalKind
from aigateway import GatewayError, GatewayReply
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
    assert "reason" not in signals[0].metadata


def test_a_stated_reason_is_kept_on_the_signal() -> None:
    transcript = _transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9))
    signals = semantic_signals(
        "job-semantic-1",
        transcript,
        {
            "passages": [
                {
                    "text": "hello world",
                    "score": 0.8,
                    "reason": "  Punchy reaction that stands alone.  ",
                }
            ]
        },
    )
    assert signals[0].metadata["passage"] == "hello world"
    assert signals[0].metadata["reason"] == "Punchy reaction that stands alone."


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


def test_a_passage_that_does_not_move_forward_is_dropped() -> None:
    transcript = _transcript(("later", 5.0, 5.4), ("now", 1.0, 1.4), ("hello", 2.0, 2.4))
    signals = semantic_signals(
        "job-semantic-1",
        transcript,
        {"passages": [{"text": "later now", "score": 0.9}, {"text": "hello", "score": 0.5}]},
    )
    assert [(signal.start, signal.end, signal.score) for signal in signals] == [(2.0, 2.4, 0.5)]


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
    instruction = request["config"]["system_instruction"].lower()
    assert "timestamps" in instruction
    assert "reason" in instruction
    assert request["config"]["response_mime_type"] == "application/json"


def test_the_preferred_model_is_gemini_flash_lite() -> None:
    assert SEMANTIC_MODEL == "gemini-3.1-flash-lite"
    assert SEMANTIC_FALLBACK_MODEL == "deepseek-flash"


def test_a_missing_gemini_key_falls_through_to_deepseek(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, dict[str, object], object]] = []

    def fake_exchange(
        route: str,
        model: str,
        payload: dict[str, object],
        creds: object,
    ) -> GatewayReply:
        calls.append((route, model, payload, creds))
        return GatewayReply(status=200, text='{"passages": [{"text": "hello"}]}')

    monkeypatch.setattr("workshop.semantic.exchange", fake_exchange)
    creds = SemanticCredentials(deepseek_api_key="deepseek-only")
    signals = semantic_from_transcript(
        "job-semantic-1",
        _transcript(("hello", 0.0, 0.4)),
        creds,
    )
    assert [(route, model) for route, model, _, _ in calls] == [
        ("deepseek_chat", "deepseek-flash"),
    ]
    assert calls[0][3] is creds
    assert len(signals) == 1
    assert signals[0].start == 0.0


def test_a_batch_reply_becomes_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, object], object]] = []
    transcript = _transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9))

    def fake_exchange(
        route: str,
        model: str,
        payload: dict[str, object],
        creds: object,
    ) -> GatewayReply:
        calls.append((route, model, payload, creds))
        return GatewayReply(
            status=200,
            text='{"passages": [{"text": "hello world", "start": 99}]}',
        )

    monkeypatch.setattr("workshop.semantic.exchange", fake_exchange)
    creds = SemanticCredentials(gemini_api_key="test-key")
    signals = semantic_from_transcript("job-semantic-1", transcript, creds)
    assert [(route, model) for route, model, _, _ in calls] == [
        ("gemini_batch", "gemini-3.1-flash-lite"),
    ]
    assert calls[0][2]["contents"][0]["parts"][0]["text"] == "hello world"  # type: ignore[index]
    assert calls[0][3] is creds
    assert len(signals) == 1
    assert signals[0].start == 0.0
    assert signals[0].end == 0.9


def test_a_busy_gemini_call_uses_deepseek(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, dict[str, object], object]] = []
    transcript = _transcript(("hello", 0.0, 0.4), ("world", 0.4, 0.9))

    def fake_exchange(
        route: str,
        model: str,
        payload: dict[str, object],
        creds: object,
    ) -> GatewayReply:
        calls.append((route, model, payload, creds))
        if route == "gemini_batch":
            raise GatewayError("gemini-3.1-flash-lite failed: 429 RESOURCE_EXHAUSTED", status=429)
        assert route == "deepseek_chat"
        return GatewayReply(
            status=200,
            text='{"passages": [{"text": "hello world", "start": 12}]}',
        )

    monkeypatch.setattr("workshop.semantic.exchange", fake_exchange)
    creds = SemanticCredentials(gemini_api_key="test-key", deepseek_api_key="deepseek-test")
    signals = semantic_from_transcript("job-semantic-1", transcript, creds)
    assert [(route, model) for route, model, _, _ in calls] == [
        ("gemini_batch", "gemini-3.1-flash-lite"),
        ("deepseek_chat", "deepseek-flash"),
    ]
    body = calls[1][2]
    assert body["model"] == "deepseek-flash"
    messages = body["messages"]
    assert isinstance(messages, list)
    assert messages[0]["role"] == "system"
    assert "timestamps" in messages[0]["content"].lower()
    assert messages[1]["content"] == "hello world"
    assert calls[1][3] is creds
    assert len(signals) == 1
    assert signals[0].start == 0.0
    assert signals[0].end == 0.9
