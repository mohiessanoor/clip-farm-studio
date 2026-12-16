"""Vision provider. Picture-based evidence on the timeline. The provider does not cut."""

import base64
import json
from dataclasses import dataclass
from pathlib import Path

from config.credentials import VisionCredentials
from domain.signal import Signal, SignalKind
from workshop.openrouter import OpenRouterError, run_jsonl_lines
from workshop.yolo import YoloError, detection_frame

VISION_MODEL = "qwen/qwen3-vl-8b-instruct"
_FRAME_SECONDS = 0.5
_MAX_QWEN_POSTS = 40
_MIN_QWEN_GAP_SECONDS = 15.0
_INSTRUCTION = (
    "Name what the picture shows that would mark a clip-worthy moment. "
    "Return JSON with text (what is in the frame) and optional score from 0 to 1. "
    "Do not include timestamps, clip starts, or clip ends."
)

_detection_frame = detection_frame


class VisionError(Exception):
    """The vision payload could not be turned into signals."""


@dataclass(frozen=True)
class _VisionEvent:
    text: str
    score: float


def vision_detections(
    media: Path,
    duration_seconds: float,
    windows: tuple[tuple[float, float], ...] | None = None,
) -> dict[str, object]:
    """Sample at 2 frames per second inside the windows. Each hit keeps that sample's clock."""
    if not media.is_file():
        raise VisionError(f"not a file: {media}")
    if duration_seconds <= 0:
        raise VisionError("vision duration is not a positive clock")
    spans = windows if windows is not None else ((0.0, duration_seconds),)
    detections, _frames = _scan(media, duration_seconds, spans)
    return detections


def vision_request(index: int, frame: bytes) -> dict[str, object]:
    """Stable instruction first. The frame is the part that changes."""
    encoded = base64.b64encode(frame).decode("ascii")
    return {
        "custom_id": f"frame-{index}",
        "method": "POST",
        "url": "/v1/chat/completions",
        "body": {
            "model": VISION_MODEL,
            "messages": [
                {"role": "system", "content": _INSTRUCTION},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                        },
                        {"type": "text", "text": "Name this frame."},
                    ],
                },
            ],
            "response_format": {"type": "json_object"},
        },
    }


def vision_events(
    frames: tuple[bytes, ...],
    creds: VisionCredentials,
) -> dict[str, object]:
    """Qwen names at most 40 gated frames in order. A time in the reply is discarded."""
    if not frames:
        return {"events": []}
    if len(frames) > _MAX_QWEN_POSTS:
        raise VisionError(f"vision_events accepts at most {_MAX_QWEN_POSTS} gated frames")
    jsonl = "\n".join(json.dumps(vision_request(index, frame)) for index, frame in enumerate(frames))
    try:
        raw = _run_openrouter(jsonl, creds)
    except OpenRouterError as exc:
        raise VisionError(str(exc)) from exc
    return _events_from_output(raw, len(frames))


def vision_from_media(
    job_id: str,
    media: Path,
    duration_seconds: float,
    creds: VisionCredentials | None = None,
    *,
    windows: tuple[tuple[float, float], ...] = (),
) -> tuple[Signal, ...]:
    """Label selected spans only. Empty windows means no scan.

    YOLO runs inside those windows. Qwen names a gated subset. A miss still keeps the clock.
    Vision does not feed the selector, approve a highlight, veto a span, or re-rank the cut list.
    """
    if not windows:
        return ()
    try:
        detections, frames = _scan(media, duration_seconds, windows)
    except YoloError as exc:
        raise VisionError(str(exc)) from exc
    hits = detections.get("detections") if isinstance(detections, dict) else None
    if not isinstance(hits, list) or not hits:
        return ()
    if creds is None:
        events: dict[str, object] = {"events": []}
    else:
        indexes = _qwen_indexes(_hit_times(hits), len(frames))
        try:
            named = vision_events(tuple(frames[index] for index in indexes), creds)
        except VisionError:
            named = {"events": []}
        events = _place_named_events(len(hits), indexes, named)
    return vision_signals(job_id, detections, events)


def vision_signals(
    job_id: str,
    detections: object,
    payload: object,
) -> tuple[Signal, ...]:
    """YOLO owns the clock. A time on a Qwen event is discarded."""
    moments = _detections(detections)
    events = _events(payload)
    signals: list[Signal] = []
    for index, moment in enumerate(moments):
        event = events[index] if index < len(events) else None
        label = event.text if event is not None else ""
        score = event.score if event is not None else 1.0
        metadata: dict[str, object] = {"label": label} if label else {}
        signals.append(
            Signal(
                job_id=job_id,
                kind=SignalKind.VISION,
                start=moment,
                end=moment + _FRAME_SECONDS,
                score=score,
                metadata=metadata,
            )
        )
    return tuple(signals)


def _detections(payload: object) -> tuple[float, ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("detections"), list):
        raise VisionError("vision detections are not detections")
    times: list[float] = []
    for item in payload["detections"]:
        if not isinstance(item, dict):
            raise VisionError("vision detections are not detections")
        raw = item.get("time", item.get("timestamp"))
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        moment = float(raw)
        if moment < 0:
            continue
        times.append(moment)
    return tuple(times)


def _events(payload: object) -> tuple[_VisionEvent, ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        raise VisionError("vision payload is not events")
    parsed: list[_VisionEvent] = []
    for item in payload["events"]:
        if not isinstance(item, dict):
            raise VisionError("vision payload is not events")
        text = item.get("text")
        label = " ".join(text.split()) if isinstance(text, str) else ""
        parsed.append(_VisionEvent(text=label, score=_score(item.get("score"))))
    return tuple(parsed)


def _scan(
    media: Path,
    duration_seconds: float,
    windows: tuple[tuple[float, float], ...],
) -> tuple[dict[str, object], tuple[bytes, ...]]:
    if not media.is_file():
        raise VisionError(f"not a file: {media}")
    if duration_seconds <= 0:
        raise VisionError("vision duration is not a positive clock")
    hits: list[dict[str, float]] = []
    frames: list[bytes] = []
    for raw_start, raw_end in windows:
        start = max(0.0, float(raw_start))
        end = min(float(raw_end), duration_seconds)
        if end <= start:
            continue
        moment = start
        while moment < end:
            try:
                jpeg = _detection_frame(media, moment)
            except YoloError as exc:
                # A clock with no picture is a miss. One of those at the tail used to
                # discard every hit already found.
                if not _no_picture(exc):
                    raise VisionError(str(exc)) from exc
                jpeg = None
            if jpeg:
                hits.append({"time": moment})
                frames.append(jpeg)
            moment += _FRAME_SECONDS
    return {"detections": hits}, tuple(frames)


def _no_picture(exc: YoloError) -> bool:
    detail = str(exc).lower()
    return "conversion failed" in detail or "nothing was written" in detail


def _hit_times(hits: list[object]) -> tuple[float | None, ...]:
    times: list[float | None] = []
    for item in hits:
        if not isinstance(item, dict):
            times.append(None)
            continue
        raw = item.get("time", item.get("timestamp"))
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or float(raw) < 0:
            times.append(None)
            continue
        times.append(float(raw))
    return tuple(times)


def _qwen_indexes(times: tuple[float | None, ...], frame_count: int) -> tuple[int, ...]:
    """At most 40 hits, at least 15 seconds apart, spread by clock time across the log."""
    thinned: list[tuple[int, float]] = []
    last: float | None = None
    for index, moment in enumerate(times):
        if moment is None or index >= frame_count:
            continue
        if last is None or moment - last >= _MIN_QWEN_GAP_SECONDS:
            thinned.append((index, moment))
            last = moment
    if len(thinned) <= _MAX_QWEN_POSTS:
        return tuple(index for index, _moment in thinned)
    first_clock = thinned[0][1]
    span = thinned[-1][1] - first_clock
    remaining = list(thinned)
    chosen: list[int] = []
    for slot in range(_MAX_QWEN_POSTS):
        target = first_clock + span * slot / (_MAX_QWEN_POSTS - 1)
        best = min(remaining, key=lambda pair: (abs(pair[1] - target), pair[0]))
        chosen.append(best[0])
        remaining.remove(best)
    chosen.sort()
    return tuple(chosen)


def _place_named_events(
    count: int,
    indexes: tuple[int, ...],
    named: dict[str, object],
) -> dict[str, object]:
    slots = named.get("events")
    named_events = slots if isinstance(slots, list) else []
    events: list[object] = [{"text": "", "score": 1.0} for _ in range(count)]
    for slot, index in enumerate(indexes):
        if slot < len(named_events):
            events[index] = named_events[slot]
    return {"events": events}


def _run_openrouter(jsonl: str, creds: VisionCredentials) -> str:
    return run_jsonl_lines(jsonl, VISION_MODEL, creds)


def _events_from_output(raw: str, count: int) -> dict[str, object]:
    by_id: dict[str, dict[str, object]] = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line, strict=False)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        custom_id = row.get("custom_id")
        if not isinstance(custom_id, str):
            continue
        by_id[custom_id] = _event_from_row(row)
    events = [by_id.get(f"frame-{index}", {"text": "", "score": 1.0}) for index in range(count)]
    return {"events": events}


def _event_from_row(row: dict[str, object]) -> dict[str, object]:
    response = row.get("response")
    body = response.get("body") if isinstance(response, dict) else None
    choices = body.get("choices") if isinstance(body, dict) else None
    message = choices[0].get("message") if isinstance(choices, list) and choices else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        return {"text": "", "score": 1.0}
    try:
        parsed = json.loads(content, strict=False)
    except json.JSONDecodeError:
        return {"text": "", "score": 1.0}
    item = parsed
    if isinstance(parsed, dict) and isinstance(parsed.get("events"), list) and parsed["events"]:
        first = parsed["events"][0]
        item = first if isinstance(first, dict) else parsed
    if not isinstance(item, dict):
        return {"text": "", "score": 1.0}
    text = item.get("text")
    label = " ".join(text.split()) if isinstance(text, str) else ""
    try:
        return {"text": label, "score": _score(item.get("score"))}
    except VisionError:
        return {"text": "", "score": 1.0}


def _score(raw: object) -> float:
    if raw is None:
        return 1.0
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise VisionError("vision score is not a number")
    score = float(raw)
    if score < 0:
        raise VisionError("vision score is negative")
    if score > 1:
        return 1.0
    return score
