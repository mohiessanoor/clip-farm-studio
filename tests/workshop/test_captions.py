"""Clip captions use the clip clock and sit in the middle of the frame."""

from pathlib import Path

import pytest

from workshop.captions import center_filter, cues_for_clip
from workshop.transcript import Word


def test_a_clip_cue_starts_at_zero_and_drops_words_outside_the_span() -> None:
    cues = cues_for_clip(
        (
            Word(4.0, 4.4, "before"),
            Word(5.2, 5.6, "hello"),
            Word(6.0, 6.4, "there"),
            Word(40.0, 40.4, "after"),
        ),
        5.0,
        35.0,
    )
    assert len(cues) == 1
    assert cues[0].start == pytest.approx(0.2)
    assert cues[0].end == pytest.approx(1.4)
    assert cues[0].text == "hello there"


def test_the_caption_style_is_the_middle_of_the_frame() -> None:
    graph = center_filter(Path("C:/clips/clip_000.srt"))
    assert graph.startswith("subtitles=")
    assert "Alignment=5" in graph
