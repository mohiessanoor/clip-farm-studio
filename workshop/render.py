"""Cook walk: probe, extract, script, align, cut, frame."""

import uuid
from dataclasses import replace
from pathlib import Path

from config.credentials import (
    ChatCredentials,
    RenderCredentials,
    SemanticCredentials,
    VisionCredentials,
)
from domain.clip import Clip
from domain.decision import Decision
from domain.signal import Signal, SignalKind
from domain.span import Span
from workshop.align import align_script
from workshop.annotated import annotated_script, write_annotated
from workshop.chat import ChatError, chat_from_log, read_chat_log
from workshop.cut import cut_clips
from workshop.extract import extract_audio, extract_listen_clips
from workshop.frame import frame_clips
from workshop.layout import stack_layout_for
from workshop.probe import ProbeError, write_probe
from workshop.script import script_from_clips
from workshop.select import decisions_for_cut
from workshop.semantic import SemanticError, semantic_from_transcript
from workshop.spans import legal_spans
from workshop.transcript import Transcript
from workshop.vision import VisionError, vision_from_media


def render_file(
    path: Path,
    creds: RenderCredentials,
    job_id: str | None = None,
    signals: tuple[Signal, ...] = (),
) -> tuple[tuple[Clip, ...], tuple[Decision, ...], tuple[Signal, ...]]:
    """Run the workshop for one local file. Returns the legal clips and why they were kept."""
    if not path.is_file():
        raise ProbeError(f"not a file: {path}")
    # Absolute, so a clip path stored in the book resolves from any working directory.
    tray = (Path("out") / f"render_{job_id or uuid.uuid4().hex}").resolve()
    probe = write_probe(path, tray)
    wav = extract_audio(path, tray, probe)
    listen = extract_listen_clips(wav, tray, probe.duration_seconds)
    script = script_from_clips(listen, tray, creds.script)
    transcript = align_script(script.parts, listen, wav, probe.duration_seconds, tray)
    log = read_chat_log(path, tray)
    signals = signals_for_cut(
        job_id,
        transcript,
        signals,
        chat_log=log,
        media=path,
        duration_seconds=probe.duration_seconds,
        semantic_creds=creds.semantic,
        chat_creds=creds.chat,
        vision_creds=creds.vision,
    )
    write_annotated(annotated_script(transcript, signals), tray)
    decisions = decisions_for_cut(legal_spans(transcript.words), signals)
    layout = stack_layout_for(path, probe)
    clips = cut_clips(path, tuple(decision.span for decision in decisions), tray, layout)
    clips = frame_clips(
        clips,
        transcript.words,
        media=path,
        duration_seconds=probe.duration_seconds,
        layout=layout,
        creds=creds.framing,
    )
    decisions = tuple(
        replace(decision, span=Span(start=clip.start, end=clip.end, text=clip.text))
        for decision, clip in zip(decisions, clips, strict=True)
    )
    return clips, decisions, signals


def signals_for_cut(
    job_id: str | None,
    transcript: Transcript,
    extra: tuple[Signal, ...] = (),
    chat_log: str = "",
    media: Path | None = None,
    duration_seconds: float | None = None,
    *,
    semantic_creds: SemanticCredentials | None = None,
    chat_creds: ChatCredentials | None = None,
    vision_creds: VisionCredentials | None = None,
) -> tuple[Signal, ...]:
    """A job cook asks semantic, chat, and vision after align. A CLI cook keeps extra signals only."""
    if job_id is None:
        return tuple(signal for signal in extra if signal.kind is not SignalKind.SEMANTIC)
    if semantic_creds is None:
        raise SemanticError("semantic credentials are not configured")
    semantic = semantic_from_transcript(
        job_id,
        transcript,
        semantic_creds,
    )
    chat: tuple[Signal, ...] = ()
    if chat_log.strip() and chat_creds is not None:
        try:
            chat = chat_from_log(job_id, chat_log, chat_creds)
        except ChatError:
            chat = ()
    vision: tuple[Signal, ...] = ()
    if media is not None and duration_seconds is not None:
        try:
            vision = vision_from_media(job_id, media, duration_seconds, vision_creds)
        except VisionError:
            vision = ()
    return semantic + chat + vision
