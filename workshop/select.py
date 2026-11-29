"""Score legal spans. Providers do not choose a start or an end here."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum

from domain.signal import Signal, SignalKind
from workshop.spans import Span, spans_to_cut

#We only want a look up table.So we use Mapping. One weight per column, in SignalKind order. The studio sets this, not a provider. Each instance of the studio may have different weights. ie gaming has higher vision weights than other industries.
WEIGHTS: Mapping[SignalKind, float] = {
    SignalKind.SEMANTIC: 1.0,
    SignalKind.CHAT: 1.0,
    SignalKind.VISION: 1.0,
}

_CLIP_LIMIT = 5


class Chooser(Enum):
    EVEN = "even"
    SELECTOR = "selector"

#frozen audit trail because these are historical facts ie immutable.
@dataclass(frozen=True)
class Decision:
    span: Span
    cells: dict[SignalKind, float]
    score: float
    chooser: Chooser


def decision_snapshot(decision: Decision) -> dict[str, object]:
    return {
        "start": decision.span.start,
        "end": decision.span.end,
        "text": decision.span.text,
        "cells": {kind.value: decision.cells[kind] for kind in SignalKind},
        "score": decision.score,
        "chooser": decision.chooser.value,
    }


def spans_for_cut(
    spans: tuple[Span, ...],
    signals: tuple[Signal, ...],
) -> tuple[Span, ...]:
    """Score when evidence exists. Even spacing when the job has no signals yet."""
    return tuple(decision.span for decision in decisions_for_cut(spans, signals))


def decisions_for_cut(
    spans: tuple[Span, ...],
    signals: tuple[Signal, ...],
    *,
    weights: Mapping[SignalKind, float] = WEIGHTS,
    limit: int = _CLIP_LIMIT,
) -> tuple[Decision, ...]:
    """The kept windows plus why they were kept."""
    if not signals:
        return tuple(
            _decision(span, signals, weights, Chooser.EVEN)
            for span in spans_to_cut(spans, limit)
        )
    return tuple(
        _decision(span, signals, weights, Chooser.SELECTOR)
        for span in select_spans(spans, signals, weights=weights, limit=limit)
    )


def select_spans(
    spans: tuple[Span, ...],
    signals: tuple[Signal, ...],
    *,
    weights: Mapping[SignalKind, float] = WEIGHTS,
    limit: int = _CLIP_LIMIT,
) -> tuple[Span, ...]:
    """Keep at most five legal windows, highest weighted score first.

    A missing signal kind is a column of zeros. Overlaps keep the higher score,
    and a tie keeps the earlier start.
    greedy set packing algorithm. pick the highest weighted span that doesn't overlap with the previous spans.
    """
    if limit < 1 or not spans:
        return ()
    ranked = sorted(
        spans,
        key=lambda span: (-_score(span, signals, weights), span.start),
    )
    chosen: list[Span] = []
    for span in ranked:
        if any(_overlaps(span, kept) for kept in chosen):
            continue
        chosen.append(span)
        if len(chosen) == limit:
            break
    return tuple(chosen)


def _decision(
    span: Span,
    signals: tuple[Signal, ...],
    weights: Mapping[SignalKind, float],
    chooser: Chooser,
) -> Decision:
    cells = _cells(span, signals)
    return Decision(
        span=span,
        cells=cells,
        score=sum(cells[kind] * weights.get(kind, 0.0) for kind in SignalKind),
        chooser=chooser,
    )


def _score(
    span: Span,
    signals: tuple[Signal, ...],
    weights: Mapping[SignalKind, float],
) -> float:
    cells = _cells(span, signals)
    return sum(cells[kind] * weights.get(kind, 0.0) for kind in SignalKind)

#extract cells for single source of truth to prevent duplicate data. its used by other parts of the code.
def _cells(span: Span, signals: tuple[Signal, ...]) -> dict[SignalKind, float]:
    cells = {kind: 0.0 for kind in SignalKind}
    for signal in signals:
        if not _overlaps_window(span, signal.start, signal.end):
            continue
        cells[signal.kind] = max(cells[signal.kind], signal.score)
    return cells


def _overlaps(left: Span, right: Span) -> bool:
    return left.start < right.end and right.start < left.end


def _overlaps_window(span: Span, start: float, end: float) -> bool:
    return span.start < end and start < span.end
