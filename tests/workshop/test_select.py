"""The selector scores legal spans. It does not invent a start or an end."""

import json
from pathlib import Path

import pytest

from domain.signal import Signal, SignalKind
from workshop.select import (
    WEIGHTS,
    Chooser,
    decision_snapshot,
    decisions_for_cut,
    select_spans,
    spans_for_cut,
    write_decisions,
)
from workshop.spans import Span, legal_spans, spans_to_cut
from workshop.transcript import Word


def _span(start: float, end: float, text: str = "passage") -> Span:
    return Span(start=start, end=end, text=text)


def _signal(
    kind: SignalKind,
    start: float,
    end: float,
    score: float,
    job_id: str = "job-select-1",
    *,
    metadata: dict[str, object] | None = None,
) -> Signal:
    return Signal(
        job_id=job_id,
        kind=kind,
        start=start,
        end=end,
        score=score,
        metadata=metadata or {},
    )


def test_weights_are_the_studio_policy() -> None:
    assert tuple(WEIGHTS[kind] for kind in SignalKind) == (1.0, 1.0, 0.0)


def test_a_missing_signal_kind_is_a_column_of_zeros() -> None:
    spans = (_span(0, 60),)
    chosen = select_spans(spans, ())
    assert chosen == spans


def test_the_highest_dot_product_is_kept_first() -> None:
    spans = (_span(0, 60, "early"), _span(60, 120, "later"))
    signals = (
        _signal(SignalKind.SEMANTIC, 60, 80, 0.9),
        _signal(SignalKind.CHAT, 70, 90, 0.8),
    )
    chosen = select_spans(spans, signals)
    assert [span.text for span in chosen] == ["later", "early"]


def test_an_overlap_keeps_the_higher_score() -> None:
    spans = (_span(0, 60, "first"), _span(30, 90, "overlap"))
    signals = (_signal(SignalKind.SEMANTIC, 70, 80, 1.0),)
    chosen = select_spans(spans, signals)
    assert [span.text for span in chosen] == ["overlap"]


def test_vision_does_not_score_a_highlight() -> None:
    spans = (_span(0, 60, "first"), _span(30, 90, "overlap"))
    signals = (_signal(SignalKind.VISION, 70, 80, 1.0),)
    decisions = decisions_for_cut(spans, signals)
    assert all(decision.chooser is Chooser.EVEN for decision in decisions)
    assert all(decision.score == 0.0 for decision in decisions)


def test_a_tied_overlap_keeps_the_earlier_start() -> None:
    spans = (_span(0, 60, "earlier"), _span(30, 90, "later"))
    chosen = select_spans(spans, ())
    assert [span.text for span in chosen] == ["earlier"]


def test_at_most_five_highest_scores_are_kept() -> None:
    spans = tuple(_span(index * 60, index * 60 + 60, f"s{index}") for index in range(8))
    signals = tuple(
        _signal(SignalKind.SEMANTIC, span.start, span.start + 10, score=index + 1)
        for index, span in enumerate(spans)
    )
    chosen = select_spans(spans, signals)
    assert [span.text for span in chosen] == ["s7", "s6", "s5", "s4", "s3"]


def test_empty_candidates_stay_empty() -> None:
    assert select_spans((), (_signal(SignalKind.CHAT, 0, 10, 1.0),)) == ()


def _packed_minute_windows() -> tuple[Span, ...]:
    words = tuple(
        Word(second, second + 10, f"w{index}")
        for index, second in enumerate(range(0, 600, 10))
    )
    return legal_spans(words)


def test_no_signals_keep_even_spacing() -> None:
    packed = _packed_minute_windows()
    assert spans_for_cut(packed, ()) == spans_to_cut(packed)


def test_signals_use_the_selector() -> None:
    packed = _packed_minute_windows()
    last = packed[-1]
    signals = (_signal(SignalKind.SEMANTIC, last.start, last.start + 10, 1.0),)
    chosen = spans_for_cut(packed, signals)
    assert chosen[0] == last
    assert chosen != spans_to_cut(packed)


def test_empty_signals_trace_even_spacing() -> None:
    packed = _packed_minute_windows()
    decisions = decisions_for_cut(packed, ())
    assert tuple(decision.span for decision in decisions) == spans_to_cut(packed)
    assert all(decision.chooser is Chooser.EVEN for decision in decisions)
    assert all(decision.score == 0.0 for decision in decisions)
    assert all(
        decision.cells == {kind: 0.0 for kind in SignalKind} for decision in decisions
    )


def test_signals_trace_the_selector_score() -> None:
    spans = (_span(0, 60, "early"), _span(60, 120, "later"))
    signals = (
        _signal(SignalKind.SEMANTIC, 60, 80, 0.9),
        _signal(SignalKind.CHAT, 70, 90, 0.8),
    )
    decisions = decisions_for_cut(spans, signals)
    assert [decision.span.text for decision in decisions] == ["later", "early"]
    assert decisions[0].chooser is Chooser.SELECTOR
    assert decisions[0].cells == {
        SignalKind.SEMANTIC: 0.9,
        SignalKind.CHAT: 0.8,
        SignalKind.VISION: 0.0,
    }
    assert decisions[0].score == pytest.approx(1.7)
    snapshot = decision_snapshot(decisions[0])
    assert snapshot["chooser"] == "selector"
    assert snapshot["start"] == 60
    assert snapshot["end"] == 120
    assert snapshot["text"] == "later"
    assert snapshot["cells"] == {"semantic": 0.9, "chat": 0.8, "vision": 0.0}
    assert snapshot["score"] == pytest.approx(1.7)
    assert snapshot["reason"] == ""


def test_the_strongest_semantic_reason_rides_on_the_decision() -> None:
    spans = (_span(0, 60, "early"), _span(60, 120, "later"))
    signals = (
        _signal(
            SignalKind.SEMANTIC,
            60,
            80,
            0.9,
            metadata={"passage": "later", "reason": "Clear punchline."},
        ),
        _signal(
            SignalKind.SEMANTIC,
            65,
            75,
            0.4,
            metadata={"passage": "weak", "reason": "Weaker hit."},
        ),
    )
    decisions = decisions_for_cut(spans, signals)
    assert decisions[0].span.text == "later"
    assert decisions[0].reason == "Clear punchline."
    assert decision_snapshot(decisions[0])["reason"] == "Clear punchline."


def test_write_decisions_puts_reason_on_the_eval_tray(tmp_path: Path) -> None:
    spans = (_span(0, 60, "early"),)
    signals = (
        _signal(
            SignalKind.SEMANTIC,
            0,
            10,
            1.0,
            metadata={"reason": "Standalone joke."},
        ),
    )
    decisions = decisions_for_cut(spans, signals)
    path = write_decisions(decisions, tmp_path)
    assert path.name == "decisions.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload[0]["reason"] == "Standalone joke."
    assert payload[0]["score"] == pytest.approx(1.0)


def test_signals_that_miss_every_window_keep_even_spacing() -> None:
    packed = _packed_minute_windows()
    signals = (_signal(SignalKind.SEMANTIC, 10_000, 10_010, 1.0),)
    decisions = decisions_for_cut(packed, signals)
    assert tuple(decision.span for decision in decisions) == spans_to_cut(packed)
    assert all(decision.chooser is Chooser.EVEN for decision in decisions)


def test_an_overlap_loser_is_absent_from_the_trace() -> None:
    spans = (_span(0, 60, "first"), _span(30, 90, "overlap"))
    signals = (_signal(SignalKind.SEMANTIC, 70, 80, 1.0),)
    decisions = decisions_for_cut(spans, signals)
    assert [decision.span.text for decision in decisions] == ["overlap"]
