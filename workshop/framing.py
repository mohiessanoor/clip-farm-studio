"""Move clip ends after the cut. The selector does not run again."""

import json
from pathlib import Path

from google.genai import types

import envfile

envfile.load_env()

from domain.clip import Clip
from workshop.banner import overlay_hook
from workshop.cut import CutError, _run_ffmpeg
from workshop.punch import punch_clip
from workshop.gemini_batch import GeminiBatchError, _gemini_client
from workshop.layout import StackLayout
from workshop.spans import Span
from workshop.tighten import tighten_clip
from workshop.transcript import Word

FRAMING_MODEL = "gemini-2.5-flash"
_MIN_SECONDS = 25
_MAX_SECONDS = 75
_INSTRUCTION = (
    "Watch this clip. You may move the in-point and the out-point so a subject "
    "is not cropped and the clip does not start or end awkwardly. "
    "Return JSON with start and end in seconds from the start of this clip. "
    "Do not pick a new highlight. Do not use the source timeline."
)


class FramingError(Exception):
    """Gemini did not return a usable nudge."""


def framing_instruction() -> str:
    return _INSTRUCTION


def nudge_span(
    span: Span,
    words: tuple[Word, ...],
    start: float,
    end: float,
    *,
    duration_seconds: float,
    others: tuple[Span, ...] = (),
) -> Span:
    """Snap proposed clocks to words. An illegal nudge leaves the original span."""
    snapped = _snap(words, start, end)
    if snapped is None or not _legal(snapped, duration_seconds, others):
        return span
    return snapped


def nudge_from_payload(
    span: Span,
    words: tuple[Word, ...],
    payload: object,
    *,
    duration_seconds: float,
    others: tuple[Span, ...] = (),
) -> Span:
    """Payload clocks are relative to the clip. Source times on the payload are discarded."""
    clocks = _clip_clocks(span, payload)
    if clocks is None:
        return span
    return nudge_span(
        span,
        words,
        clocks[0],
        clocks[1],
        duration_seconds=duration_seconds,
        others=others,
    )


def frame_clip(
    clip: Clip,
    words: tuple[Word, ...],
    *,
    media: Path,
    duration_seconds: float,
    others: tuple[Span, ...] = (),
    layout: StackLayout | None = None,
) -> Clip:
    """Gemini watches the file. An illegal or missing nudge leaves the original clip."""
    span = Span(start=clip.start, end=clip.end, text=clip.text)
    try:
        payload = _payload_from_clip(clip)
    except FramingError:
        return clip
    nudged = nudge_from_payload(
        span,
        words,
        payload,
        duration_seconds=duration_seconds,
        others=others,
    )
    if nudged is span:
        return clip
    try:
        return _recut(media, clip, nudged, layout)
    except FramingError:
        return clip


def frame_clips(
    clips: tuple[Clip, ...],
    words: tuple[Word, ...],
    *,
    media: Path,
    duration_seconds: float,
    layout: StackLayout | None = None,
) -> tuple[Clip, ...]:
    """Watch each cut. Neighbours are the other clips, including earlier nudges."""
    framed: list[Clip] = []
    spans = [Span(start=clip.start, end=clip.end, text=clip.text) for clip in clips]
    for index, clip in enumerate(clips):
        others = tuple(span for other, span in enumerate(spans) if other != index)
        result = frame_clip(
            clip,
            words,
            media=media,
            duration_seconds=duration_seconds,
            others=others,
            layout=layout,
        )
        framed.append(result)
        spans[index] = Span(start=result.start, end=result.end, text=result.text)
    return tuple(framed)


def _clip_clocks(span: Span, payload: object) -> tuple[float, float] | None:
    if not isinstance(payload, dict):
        return None
    raw_start = payload.get("start")
    raw_end = payload.get("end")
    if isinstance(raw_start, bool) or not isinstance(raw_start, (int, float)):
        return None
    if isinstance(raw_end, bool) or not isinstance(raw_end, (int, float)):
        return None
    if raw_start < 0 or raw_end <= raw_start:
        return None
    return (span.start + float(raw_start), span.start + float(raw_end))


def _payload_from_clip(clip: Clip) -> object:
    try:
        client = _gemini_client()
    except GeminiBatchError as exc:
        raise FramingError(str(exc)) from exc
    uploaded = None
    try:
        uploaded = client.files.upload(
            file=str(clip.path),
            config=types.UploadFileConfig(mime_type="video/mp4"),
        )
        response = client.models.generate_content(
            model=FRAMING_MODEL,
            contents=[uploaded],
            config=types.GenerateContentConfig(
                system_instruction=_INSTRUCTION,
                response_mime_type="application/json",
            ),
        )
    except FramingError:
        raise
    except Exception as exc:
        detail = str(exc).strip() or exc.__class__.__name__
        raise FramingError(f"{FRAMING_MODEL} failed: {detail}") from exc
    finally:
        if uploaded is not None and getattr(uploaded, "name", None):
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass
    raw = (getattr(response, "text", None) or "").strip()
    if not raw:
        raise FramingError(f"{FRAMING_MODEL} failed: returned no text")
    try:
        return json.loads(raw, strict=False)
    except json.JSONDecodeError as exc:
        raise FramingError(f"{FRAMING_MODEL} failed: did not return JSON") from exc


def _recut(media: Path, clip: Clip, span: Span, layout: StackLayout | None = None) -> Clip:
    try:
        _run_ffmpeg(media, span, clip.path, layout)
    except CutError as exc:
        raise FramingError(str(exc)) from exc
    tighten_clip(clip.path)
    overlay_hook(clip.path, span.text)
    punch_clip(clip.path)
    return Clip(start=span.start, end=span.end, text=span.text, path=clip.path)


def _snap(words: tuple[Word, ...], start: float, end: float) -> Span | None:
    if not words:
        return None
    starts = tuple(word.start for word in words)
    ends = tuple(word.end for word in words)
    left = _nearest(starts, start)
    right = _nearest(ends, end)
    covered = tuple(word for word in words if word.start >= left and word.end <= right)
    if not covered:
        return None
    return Span(
        start=covered[0].start,
        end=covered[-1].end,
        text=" ".join(word.text for word in covered),
    )


def _nearest(choices: tuple[float, ...], value: float) -> float:
    return min(choices, key=lambda moment: (abs(moment - value), moment))


def _legal(span: Span, duration_seconds: float, others: tuple[Span, ...]) -> bool:
    length = span.end - span.start
    if length < _MIN_SECONDS or length > _MAX_SECONDS:
        return False
    if span.start < 0 or span.end > duration_seconds:
        return False
    return all(not (span.start < other.end and other.start < span.end) for other in others)
