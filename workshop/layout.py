"""Crop a corner webcam and the remaining gameplay. Skip when there is no PiP."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from workshop.probe import Probe
from workshop.yolo import YoloError, extract_frame, person_boxes

_MIN_PERSON_AREA = 0.02
_MAX_PERSON_AREA = 0.35
_CORNER_GUTTER = 0.18
_PAD = 0.2
_STACK_WIDTH = 1080


@dataclass(frozen=True)
class Crop:
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class StackLayout:
    webcam: Crop
    gameplay: Crop


def layout_from_person_boxes(
    width: int,
    height: int,
    boxes: tuple[tuple[int, int, int, int], ...],
) -> StackLayout | None:
    """A small person box in a corner is the webcam. The leftover rectangle is gameplay."""
    if width < 2 or height < 2:
        return None
    frame = width * height
    best: tuple[int, int, int, int] | None = None
    best_area = 0
    for box in boxes:
        area = max(0, box[2] - box[0]) * max(0, box[3] - box[1])
        if area < _MIN_PERSON_AREA * frame or area > _MAX_PERSON_AREA * frame:
            continue
        if not _in_corner(width, height, box):
            continue
        if area > best_area:
            best = box
            best_area = area
    if best is None:
        return None
    webcam = _padded(width, height, best)
    gameplay = _leftover(width, height, webcam)
    if gameplay is None:
        return None
    return StackLayout(webcam=webcam, gameplay=gameplay)


def stack_filter(layout: StackLayout) -> str:
    """Webcam on top, gameplay on the bottom. Same output width."""
    cam = layout.webcam
    game = layout.gameplay
    return (
        f"[0:v]crop={cam.w}:{cam.h}:{cam.x}:{cam.y},scale={_STACK_WIDTH}:-2,setsar=1[cam];"
        f"[0:v]crop={game.w}:{game.h}:{game.x}:{game.y},scale={_STACK_WIDTH}:-2,setsar=1[game];"
        f"[cam][game]vstack=inputs=2[v]"
    )


def stack_layout_for(media: Path, probe: Probe) -> StackLayout | None:
    """One sample near the start. A detector miss means a plain cut."""
    moment = 1.0 if probe.duration_seconds > 1.0 else 0.0
    try:
        with TemporaryDirectory() as raw:
            frame = Path(raw) / "frame.jpg"
            extract_frame(media, moment, frame)
            boxes = person_boxes(frame)
    except YoloError:
        return None
    return layout_from_person_boxes(probe.width, probe.height, boxes)


def _in_corner(width: int, height: int, box: tuple[int, int, int, int]) -> bool:
    x1, y1, x2, y2 = box
    gutter_x = width * _CORNER_GUTTER
    gutter_y = height * _CORNER_GUTTER
    near_left = x1 <= gutter_x
    near_right = x2 >= width - gutter_x
    near_top = y1 <= gutter_y
    near_bottom = y2 >= height - gutter_y
    return (near_left or near_right) and (near_top or near_bottom)


def _padded(width: int, height: int, box: tuple[int, int, int, int]) -> Crop:
    x1, y1, x2, y2 = box
    pad_x = int((x2 - x1) * _PAD)
    pad_y = int((y2 - y1) * _PAD)
    return _even_crop(
        width,
        height,
        x1 - pad_x,
        y1 - pad_y,
        (x2 - x1) + 2 * pad_x,
        (y2 - y1) + 2 * pad_y,
    )


def _leftover(width: int, height: int, webcam: Crop) -> Crop | None:
    left = _even_crop(width, height, 0, 0, webcam.x, height)
    right = _even_crop(width, height, webcam.x + webcam.w, 0, width - (webcam.x + webcam.w), height)
    top = _even_crop(width, height, 0, 0, width, webcam.y)
    bottom = _even_crop(width, height, 0, webcam.y + webcam.h, width, height - (webcam.y + webcam.h))
    candidates = [crop for crop in (left, right, top, bottom) if crop.w >= 2 and crop.h >= 2]
    if not candidates:
        return None
    return max(candidates, key=lambda crop: crop.w * crop.h)


def _even_crop(width: int, height: int, x: int, y: int, w: int, h: int) -> Crop:
    x = max(0, x - x % 2)
    y = max(0, y - y % 2)
    w = max(0, w - w % 2)
    h = max(0, h - h % 2)
    if x + w > width:
        w = (width - x) - (width - x) % 2
    if y + h > height:
        h = (height - y) - (height - y) % 2
    return Crop(x=x, y=y, w=max(0, w), h=max(0, h))
