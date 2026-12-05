"""Local detector clock. ffmpeg seeks; ultralytics names nothing."""

import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

from config.loader import safe_subprocess_env

_YOLO_WEIGHTS = "yolo11n.pt"


class YoloError(Exception):
    """A frame could not be grabbed or scored."""


def frame_bytes(media: Path, moment: float) -> bytes:
    with tempfile.TemporaryDirectory() as raw:
        frame = Path(raw) / "frame.jpg"
        extract_frame(media, moment, frame)
        return frame.read_bytes()


def detection_frame(media: Path, moment: float) -> bytes | None:
    """One ffmpeg seek. Bytes when YOLO sees a box, otherwise None."""
    with tempfile.TemporaryDirectory() as raw:
        frame = Path(raw) / "frame.jpg"
        extract_frame(media, moment, frame)
        if not boxes_on(frame):
            return None
        return frame.read_bytes()


def frame_has_detection(media: Path, moment: float) -> bool:
    return detection_frame(media, moment) is not None


def extract_frame(media: Path, moment: float, destination: Path) -> None:
    completed = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-ss",
            f"{moment:.3f}",
            "-i",
            str(media),
            "-frames:v",
            "1",
            str(destination),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=safe_subprocess_env(),
    )
    if completed.returncode != 0 or not destination.is_file():
        detail = completed.stderr.strip() or "ffmpeg failed"
        raise YoloError(detail)

#one model instance to be reused forever.
@lru_cache(maxsize=1)
def _model() -> Any:
    import ultralytics

    yolo_cls: Any = getattr(ultralytics, "YOLO")
    return yolo_cls(_YOLO_WEIGHTS)


def boxes_on(frame: Path) -> bool:
    results = _model().predict(source=str(frame), verbose=False, device="cpu")
    if not results:
        return False
    boxes = getattr(results[0], "boxes", None)
    return boxes is not None and len(boxes) > 0


def person_boxes(frame: Path) -> tuple[tuple[int, int, int, int], ...]:
    results = _model().predict(source=str(frame), verbose=False, device="cpu")
    if not results:
        return ()
    boxes = getattr(results[0], "boxes", None)
    names = getattr(results[0], "names", None) or {}
    if boxes is None:
        return ()
    found: list[tuple[int, int, int, int]] = []
    for box in boxes:
        cls = int(box.cls[0]) if getattr(box, "cls", None) is not None else -1
        label = names.get(cls, "")
        if label != "person":
            continue
        xyxy = box.xyxy[0].tolist()
        found.append((int(xyxy[0]), int(xyxy[1]), int(xyxy[2]), int(xyxy[3])))
    return tuple(found)
