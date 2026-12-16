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
from workshop.extract import extract_audio, extract_listen_clips, wav_seconds
from workshop.frame import frame_clips
from workshop.probe import ProbeError, write_probe
from workshop.script import script_from_clips
from workshop.select import decisions_for_cut, write_decisions
from workshop.semantic import SemanticError, semantic_from_transcript
from workshop.spans import legal_spans
from workshop.transcript import Transcript
from workshop.tray import render_tray
from workshop.vision import VisionError, vision_from_media


def render_file(
    path: Path,
    creds: RenderCredentials,
    job_id: str | None = None,
    signals: tuple[Signal, ...] = (),
    *,
    stream: str | None = None,
) -> tuple[tuple[Clip, ...], tuple[Decision, ...], tuple[Signal, ...]]:
    """Run the workshop for one local file. Returns the legal clips and why they were kept."""
    if not path.is_file():
        raise ProbeError(f"not a file: {path}")
    # Absolute, so a clip path stored in the book resolves from any working directory.
    tray = render_tray(job_id or uuid.uuid4().hex, stream)
    probe = write_probe(path, tray)
    wav = extract_audio(path, tray, probe)
    listen = extract_listen_clips(wav, tray, probe.duration_seconds)
    # Align and cut against the pcm that exists, not the probe label.
    audio_seconds = wav_seconds(wav)
    script = script_from_clips(listen, tray, creds.script)
    transcript = align_script(script.parts, listen, wav, audio_seconds, tray)
    log = read_chat_log(path, tray)
    if job_id is None:
        signals = signals_for_cli(signals)
    else:
        if creds.semantic is None:
            raise SemanticError("semantic credentials are not configured")
        signals = signals_for_job(
            job_id,
            transcript,
            creds.semantic,
            chat_log=log,
            chat_creds=creds.chat,
        )
    decisions = decisions_for_cut(legal_spans(transcript.words), signals)
    if job_id is not None:
        vision = vision_on_decisions(
            job_id,
            path,
            audio_seconds,
            decisions,
            creds.vision,
        )
        signals = signals + vision
    write_annotated(annotated_script(transcript, signals), tray)
    clips = cut_clips(
        path,
        tuple(decision.span for decision in decisions),
        tray,
        transcript.words,
    )
    clips = frame_clips(
        clips,
        transcript.words,
        media=path,
        duration_seconds=audio_seconds,
        creds=creds.framing,
    )
    decisions = tuple(
        replace(decision, span=Span(start=clip.start, end=clip.end, text=clip.text))
        for decision, clip in zip(decisions, clips, strict=True)
    )
    write_decisions(decisions, tray)
    return clips, decisions, signals


def signals_for_cli(extra: tuple[Signal, ...] = ()) -> tuple[Signal, ...]:
    """A CLI cook keeps injected signals and does not call providers. Semantic extras are dropped."""
    return tuple(signal for signal in extra if signal.kind is not SignalKind.SEMANTIC)


def signals_for_job(
    job_id: str,
    transcript: Transcript,
    semantic_creds: SemanticCredentials,
    *,
    chat_log: str = "",
    chat_creds: ChatCredentials | None = None,
) -> tuple[Signal, ...]:
    """A ledger cook asks semantic, then optional chat, after align. Vision is later."""
    semantic = semantic_from_transcript(job_id, transcript, semantic_creds)
    chat: tuple[Signal, ...] = ()
    if chat_log.strip() and chat_creds is not None:
        try:
            chat = chat_from_log(job_id, chat_log, chat_creds)
        except ChatError:
            chat = ()
    return semantic + chat


def vision_on_decisions(
    job_id: str,
    media: Path,
    duration_seconds: float,
    decisions: tuple[Decision, ...],
    vision_creds: VisionCredentials | None = None,
) -> tuple[Signal, ...]:
    """Label the kept windows for the book. Vision does not approve or drop a decision.

    Empty hits or a failed pass leave the cut list unchanged. Vision never decides
    whether semantic or chat was right.
    """
    windows = tuple((decision.span.start, decision.span.end) for decision in decisions)
    try:
        return vision_from_media(
            job_id,
            media,
            duration_seconds,
            vision_creds,
            windows=windows,
        )
    except VisionError:
        return ()
