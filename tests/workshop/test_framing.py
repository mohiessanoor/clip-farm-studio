"""A nudge may move ends. The transcript still owns the clocks."""

from pathlib import Path

import pytest

from aigateway import GatewayError, GatewayReply
from config.credentials import FramingCredentials
from domain.clip import Clip
from workshop.frame import (
    FRAMING_MODEL,
    framing_instruction,
    frame_clip,
    frame_clips,
    nudge_from_payload,
    nudge_span,
)
from workshop.spans import Span
from workshop.transcript import Word


def _words(*spans: tuple[float, float]) -> tuple[Word, ...]:
    return tuple(Word(start, end, f"w{index}") for index, (start, end) in enumerate(spans))


def _minute() -> tuple[tuple[Word, ...], Span]:
    words = _words(*[(second, second + 10) for second in range(0, 60, 10)])
    span = Span(start=0.0, end=60.0, text=" ".join(word.text for word in words))
    return words, span


def test_a_legal_nudge_snaps_to_word_boundaries() -> None:
    words, span = _minute()
    nudged = nudge_span(span, words, 11.0, 49.0, duration_seconds=120.0)
    assert nudged.start == 10.0
    assert nudged.end == 50.0
    assert nudged.text == "w1 w2 w3 w4"
    assert span.start == 0.0


def test_a_short_nudge_leaves_the_original_span() -> None:
    words, span = _minute()
    assert nudge_span(span, words, 0.0, 20.0, duration_seconds=120.0) is span


def test_an_overlap_leaves_the_original_span() -> None:
    words, span = _minute()
    neighbour = Span(start=50.0, end=110.0, text="later")
    assert nudge_span(span, words, 10.0, 60.0, duration_seconds=180.0, others=(neighbour,)) is span


def test_a_nudge_past_the_probe_leaves_the_original_span() -> None:
    words, span = _minute()
    assert nudge_span(span, words, 0.0, 60.0, duration_seconds=59.0) is span


def test_payload_times_are_relative_to_the_clip() -> None:
    words = _words(*[(second, second + 10) for second in range(70, 130, 10)])
    span = Span(start=70.0, end=130.0, text=" ".join(word.text for word in words))
    nudged = nudge_from_payload(
        span,
        words,
        {"start": 11.0, "end": 49.0, "time": 99.0},
        duration_seconds=200.0,
    )
    assert nudged.start == 80.0
    assert nudged.end == 120.0
    assert nudged.text == "w1 w2 w3 w4"


def test_a_payload_that_is_not_clocks_leaves_the_span() -> None:
    words, span = _minute()
    assert nudge_from_payload(span, words, {"passages": []}, duration_seconds=120.0) is span


def test_the_instruction_names_this_clip_not_a_new_highlight() -> None:
    text = framing_instruction().lower()
    assert FRAMING_MODEL == "gemini-2.5-flash"
    assert "this clip" in text
    assert "highlight" in text


def test_frame_clip_recuts_a_legal_nudge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    words, span = _minute()
    clip = Clip(start=0.0, end=60.0, text=span.text, path=tmp_path / "clip_000.mp4")
    clip.path.write_bytes(b"clip")
    seen: dict[str, object] = {}

    def fake_recut(media: Path, original: Clip, nudged: Span, layout=None) -> Clip:
        seen["media"] = media
        seen["span"] = nudged
        return Clip(start=nudged.start, end=nudged.end, text=nudged.text, path=original.path)

    def fake_exchange(
        route: str,
        model: str,
        payload: dict[str, object],
        creds: object,
    ) -> GatewayReply:
        seen["route"] = route
        seen["model"] = model
        seen["payload"] = payload
        seen["creds"] = creds
        return GatewayReply(status=200, text='{"start": 11.0, "end": 49.0}')

    monkeypatch.setattr("workshop.frame.exchange", fake_exchange)
    monkeypatch.setattr("workshop.frame._recut", fake_recut)
    media = tmp_path / "source.mp4"
    media.write_bytes(b"source")
    creds = FramingCredentials(gemini_api_key="test-key")
    result = frame_clip(
        clip,
        words,
        media=media,
        duration_seconds=120.0,
        creds=creds,
    )
    assert seen["route"] == "gemini_generate"
    assert seen["model"] == "gemini-2.5-flash"
    assert seen["creds"] is creds
    payload = seen["payload"]
    assert isinstance(payload, dict)
    assert payload["path"] == str(clip.path)
    assert payload["mime_type"] == "video/mp4"
    assert result.start == 10.0
    assert result.end == 50.0
    assert seen["media"] == media
    assert seen["span"].start == 10.0


def test_a_gemini_failure_leaves_the_clip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    words, span = _minute()
    clip = Clip(start=0.0, end=60.0, text=span.text, path=tmp_path / "clip_000.mp4")
    clip.path.write_bytes(b"clip")

    def boom(*_args: object, **_kwargs: object) -> GatewayReply:
        raise GatewayError("missing gemini credential")

    monkeypatch.setattr("workshop.frame.exchange", boom)
    result = frame_clip(
        clip,
        words,
        media=tmp_path / "source.mp4",
        duration_seconds=120.0,
        creds=FramingCredentials(gemini_api_key="test-key"),
    )
    assert result is clip


def test_frame_clips_passes_neighbours(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    words, _span = _minute()
    first = Clip(start=0.0, end=60.0, text="a", path=tmp_path / "clip_000.mp4")
    second = Clip(start=70.0, end=130.0, text="b", path=tmp_path / "clip_001.mp4")
    first.path.write_bytes(b"a")
    second.path.write_bytes(b"b")
    seen: list[tuple[tuple[float, float], ...]] = []

    def fake_frame_clip(
        clip: Clip,
        words: tuple[Word, ...],
        *,
        media: Path,
        duration_seconds: float,
        others: tuple[Span, ...] = (),
        layout=None,
        creds=None,
    ) -> Clip:
        seen.append(tuple((other.start, other.end) for other in others))
        if clip.start == 0.0:
            return Clip(start=10.0, end=50.0, text="nudged", path=clip.path)
        return clip

    monkeypatch.setattr("workshop.frame.frame_clip", fake_frame_clip)
    media = tmp_path / "source.mp4"
    media.write_bytes(b"source")
    result = frame_clips(
        (first, second),
        words,
        media=media,
        duration_seconds=200.0,
        creds=FramingCredentials(gemini_api_key="test-key"),
    )
    assert seen == [((70.0, 130.0),), ((10.0, 50.0),)]
    assert result[0].start == 10.0
    assert result[1] is second
