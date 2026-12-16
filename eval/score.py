"""Score frozen decisions against operator labels. Does not cook or reprice."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from eval.ingest import DecisionTelemetry, ingest_decisions
from eval.labels import ClipLabels, LabelWindow, load_labels

DEFAULT_IOU_THRESHOLD = 0.5
DEFAULT_TOP_K = 5


class ScoreError(Exception):
    """A window or tray cannot be scored."""


@dataclass(frozen=True)
class ScoreResult:
    fixture_id: str
    gold_count: int
    kept_count: int
    hits: int
    recall: float | None
    precision: float | None
    threshold: float = DEFAULT_IOU_THRESHOLD

    def to_dict(self) -> dict[str, float | int | str | None]:
        return {
            "fixture_id": self.fixture_id,
            "gold_count": self.gold_count,
            "kept_count": self.kept_count,
            "hits": self.hits,
            "recall": self.recall,
            "precision": self.precision,
            "threshold": self.threshold,
        }


def window_iou(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    _require_legal_span(a_start, a_end)
    _require_legal_span(b_start, b_end)
    intersection = min(a_end, b_end) - max(a_start, b_start)
    if intersection <= 0:
        return 0.0
    union = (a_end - a_start) + (b_end - b_start) - intersection
    return intersection / union


def score_decisions(
    labels: ClipLabels,
    decisions: Sequence[DecisionTelemetry],
    *,
    threshold: float = DEFAULT_IOU_THRESHOLD,
    top_k: int = DEFAULT_TOP_K,
) -> ScoreResult:
    kept = tuple(decisions[:top_k])
    gold = labels.windows
    hits = _greedy_hits(gold, kept, threshold=threshold)
    gold_count = len(gold)
    kept_count = len(kept)
    return ScoreResult(
        fixture_id=labels.fixture_id,
        gold_count=gold_count,
        kept_count=kept_count,
        hits=hits,
        recall=None if gold_count == 0 else hits / gold_count,
        precision=None if kept_count == 0 else hits / kept_count,
        threshold=threshold,
    )


def score_tray(tray: Path, labels_path: Path) -> ScoreResult:
    labels = load_labels(labels_path)
    decisions_path = Path(tray) / "decisions.json"
    if not decisions_path.is_file():
        raise ScoreError(f"decisions.json is missing: {decisions_path}")
    try:
        decisions = ingest_decisions(decisions_path)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ScoreError(f"decisions.json cannot be read: {exc}") from exc
    return score_decisions(labels, decisions)


def _require_legal_span(start: float, end: float) -> None:
    for value, name in ((start, "start"), (end, "end")):
        if not math.isfinite(value):
            raise ScoreError(f"{name} must be finite")
        if value < 0:
            raise ScoreError(f"{name} must not be negative")
    if end <= start:
        raise ScoreError("start must be less than end")


def _greedy_hits(
    gold: Sequence[LabelWindow],
    kept: Sequence[DecisionTelemetry],
    *,
    threshold: float,
) -> int:
    pairs: list[tuple[float, int, int]] = []
    for gold_index, window in enumerate(gold):
        for kept_index, decision in enumerate(kept):
            iou = window_iou(window.start, window.end, decision.start, decision.end)
            if iou >= threshold:
                pairs.append((iou, gold_index, kept_index))
    pairs.sort(key=lambda item: item[0], reverse=True)
    used_gold: set[int] = set()
    used_kept: set[int] = set()
    hits = 0
    for _iou, gold_index, kept_index in pairs:
        if gold_index in used_gold or kept_index in used_kept:
            continue
        used_gold.add(gold_index)
        used_kept.add(kept_index)
        hits += 1
    return hits
