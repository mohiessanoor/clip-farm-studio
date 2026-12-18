"""The shelf winner is the clip with the highest decision score."""

from pathlib import Path

from domain.clip import Clip
from domain.decision import Chooser, Decision
from domain.signal import SignalKind
from domain.span import Span
from query.shelf import pick_winner


def _decision(score: float) -> Decision:
    return Decision(
        span=Span(start=0.1, end=60.0, text="x"),
        cells={SignalKind.SEMANTIC: score, SignalKind.CHAT: 0.0, SignalKind.VISION: 0.0},
        score=score,
        chooser=Chooser.SELECTOR,
        reason="r",
    )


def _clip(name: str) -> Clip:
    return Clip(start=0.1, end=60.0, text="x", path=Path(name))


def test_a_later_higher_scoring_clip_wins() -> None:
    clips = (_clip("a.mp4"), _clip("b.mp4"))
    winner, score = pick_winner(clips, (_decision(0.2), _decision(0.9)))
    assert winner is clips[1]
    assert score == 0.9


def test_the_first_clip_wins_without_decisions() -> None:
    clips = (_clip("a.mp4"), _clip("b.mp4"))
    assert pick_winner(clips, ()) == (clips[0], 0.0)
