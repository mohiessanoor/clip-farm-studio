"""Score legal spans. Providers do not choose a start or an end here."""

import json
from collections.abc import Mapping
from pathlib import Path

from domain.decision import Chooser, Decision
from domain.signal import Signal, SignalKind
from domain.span import Span
from workshop.spans import spans_to_cut

#We only want a look up table.So we use Mapping. One weight per column, in SignalKind order. The studio sets this, not a provider. Each instance of the studio may have different weights. ie gaming has higher vision weights than other industries.
WEIGHTS: Mapping[SignalKind, float] = {
    SignalKind.SEMANTIC: 1.0,
    SignalKind.CHAT: 1.0,
    # Vision labels kept windows after select. It does not score or veto a highlight.
    SignalKind.VISION: 0.0,
}

_CLIP_LIMIT = 5
_DECISIONS_NAME = "decisions.json"

#frozen audit trail because these are historical facts ie immutable.


def decision_snapshot(decision: Decision) -> dict[str, object]:
    return {
        "start": decision.span.start,
        "end": decision.span.end,
        "text": decision.span.text,
        "cells": {kind.value: decision.cells.get(kind, 0.0) for kind in SignalKind},
        "score": decision.score,
        "chooser": decision.chooser.value,
        "reason": decision.reason,
    }


def write_decisions(decisions: tuple[Decision, ...], tray: Path) -> Path:
    """Tray file Stage 7 eval reads: kept windows, scores, and provider reasons."""
    tray.mkdir(parents=True, exist_ok=True)
    destination = tray / _DECISIONS_NAME
    payload = [decision_snapshot(decision) for decision in decisions]
    destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return destination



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
    if not signals or all(_score(span, signals, weights) == 0.0 for span in spans):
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
        reason=_semantic_reason(span, signals),
    )


def _semantic_reason(span: Span, signals: tuple[Signal, ...]) -> str:
    """Why the strongest overlapping semantic passage named this window."""
    best: Signal | None = None
    for signal in signals:
        if signal.kind is not SignalKind.SEMANTIC:
            continue
        if not _overlaps_window(span, signal.start, signal.end):
            continue
        if best is None or signal.score > best.score:
            best = signal
    if best is None:
        return ""
    raw = best.metadata.get("reason", "")
    return raw.strip() if isinstance(raw, str) else ""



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
