"""Operator-authored clip windows. Not a cook, not a golden that updates itself."""

import json
import math
from dataclasses import dataclass
from pathlib import Path


class LabelError(Exception):
    """The labels file is missing or illegal."""


def _blank(value: str | None) -> bool:
    return value is None or not str(value).strip()


def _finite_non_negative(value: object, *, field: str) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise LabelError(f"{field} must be a number") from exc
    if not math.isfinite(number) or number < 0:
        raise LabelError(f"{field} must be finite and not negative")
    return number


@dataclass(frozen=True)
class LabelWindow:
    start: float
    end: float

    def __post_init__(self) -> None:
        start = _finite_non_negative(self.start, field="start")
        end = _finite_non_negative(self.end, field="end")
        if end <= start:
            raise LabelError("start must be less than end")
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)


@dataclass(frozen=True)
class ClipLabels:
    fixture_id: str
    windows: tuple[LabelWindow, ...]

    def __post_init__(self) -> None:
        if _blank(self.fixture_id):
            raise LabelError("fixture_id is required")
        object.__setattr__(self, "fixture_id", str(self.fixture_id).strip())


def load_labels(path: Path) -> ClipLabels:
    labels_path = Path(path)
    if not labels_path.is_file():
        raise LabelError(f"labels file is missing: {labels_path}")
    try:
        payload = json.loads(labels_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise LabelError("labels file is not JSON") from exc
    if not isinstance(payload, dict):
        raise LabelError("labels payload must be an object")
    if payload.get("kind") != "clip_labels":
        raise LabelError("payload is not clip_labels")
    raw_windows = payload.get("windows")
    if raw_windows is None:
        raise LabelError("windows is required")
    if not isinstance(raw_windows, list):
        raise LabelError("windows must be a list")
    windows = tuple(_window_from_payload(item) for item in raw_windows)
    return ClipLabels(fixture_id=str(payload.get("fixture_id") or ""), windows=windows)


def _window_from_payload(item: object) -> LabelWindow:
    if not isinstance(item, dict):
        raise LabelError("each window must be an object")
    return LabelWindow(start=item.get("start"), end=item.get("end"))  # type: ignore[arg-type]
