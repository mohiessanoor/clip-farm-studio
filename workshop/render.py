"""CLI door: probe, extract, script, align, cut, frame."""

import sys
import uuid
from dataclasses import replace
from pathlib import Path

import envfile

envfile.load_env()

from domain.clip import Clip
from domain.signal import Signal, SignalKind
from workshop.align import AlignError, align_script
from workshop.cut import CutError, cut_clips
from workshop.prepare import extract_audio, extract_listen_clips
from workshop.probe import ProbeError, write_probe
from workshop.script import ScriptError, script_from_clips
from workshop.select import Decision, decisions_for_cut
from workshop.chat import ChatError, chat_from_log, read_chat_log
from workshop.semantic import SemanticError, semantic_from_transcript
from workshop.annotated import annotated_script, write_annotated
from workshop.framing import frame_clips
from workshop.layout import stack_layout_for
from workshop.spans import Span, legal_spans
from workshop.transcript import Transcript, TranscriptError
from workshop.vision import VisionError, vision_from_media


def render_file(
    path: Path,
    job_id: str | None = None,
    signals: tuple[Signal, ...] = (),
) -> tuple[tuple[Clip, ...], tuple[Decision, ...], tuple[Signal, ...]]:
    """Run the workshop for one local file. Returns the legal clips and why they were kept."""
    if not path.is_file():
        raise ProbeError(f"not a file: {path}")
    tray = Path("out") / f"render_{job_id or uuid.uuid4().hex}"
    probe = write_probe(path, tray)
    wav = extract_audio(path, tray, probe)
    listen = extract_listen_clips(wav, tray, probe.duration_seconds)
    script = script_from_clips(listen, tray)
    transcript = align_script(script.parts, listen, wav, probe.duration_seconds, tray)
    log = read_chat_log(path, tray)
    signals = signals_for_cut(job_id, transcript, signals, chat_log=log, media=path, duration_seconds=probe.duration_seconds)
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
    )
    decisions = tuple(
        replace(decision, span=Span(start=clip.start, end=clip.end, text=clip.text))
        for decision, clip in zip(decisions, clips)
    )
    return clips, decisions, signals


def signals_for_cut(
    job_id: str | None,
    transcript: Transcript,
    extra: tuple[Signal, ...] = (),
    chat_log: str = "",
    media: Path | None = None,
    duration_seconds: float | None = None,
) -> tuple[Signal, ...]:
    """A job cook asks semantic, chat, and vision after align. A CLI cook keeps extra signals only."""
    if job_id is None:
        return tuple(signal for signal in extra if signal.kind is not SignalKind.SEMANTIC)
    kept = tuple(
        signal
        for signal in extra
        if signal.kind not in {SignalKind.SEMANTIC, SignalKind.CHAT, SignalKind.VISION}
    )
    semantic = semantic_from_transcript(job_id, transcript)
    chat: tuple[Signal, ...] = ()
    if chat_log.strip():
        try:
            chat = chat_from_log(job_id, chat_log)
        except ChatError:
            chat = ()
    vision: tuple[Signal, ...] = ()
    if media is not None and duration_seconds is not None:
        try:
            vision = vision_from_media(job_id, media, duration_seconds)
        except VisionError:
            vision = ()
    return kept + semantic + chat + vision


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: render.py <media-file>", file=sys.stderr)
        return 2
    try:
        output, _decisions, _signals = render_file(Path(argv[1]))
    except (ProbeError, TranscriptError, ScriptError, AlignError, CutError, SemanticError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(output[0].path.parent.parent)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
