"""CLI door: probe, extract, script, align, cut."""

import sys
import uuid
from pathlib import Path

from domain.clip import Clip
from workshop.align import AlignError, align_script
from workshop.cut import CutError, cut_clips
from workshop.prepare import extract_audio, extract_listen_clips
from workshop.probe import ProbeError, write_probe
from workshop.script import ScriptError, script_from_clips
from workshop.spans import legal_spans, spans_to_cut
from workshop.transcript import TranscriptError


def render_file(path: Path, job_id: str | None = None) -> tuple[Clip, ...]:
    """Run the workshop for one local file. Returns the legal clips."""
    if not path.is_file():
        raise ProbeError(f"not a file: {path}")
    tray = Path("out") / f"render_{job_id or uuid.uuid4().hex}"
    probe = write_probe(path, tray)
    wav = extract_audio(path, tray, probe)
    listen = extract_listen_clips(wav, tray)
    script = script_from_clips(listen, tray)
    transcript = align_script(script.text, wav, probe.duration_seconds, tray)
    spans = spans_to_cut(legal_spans(transcript.words))
    return cut_clips(path, spans, tray)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: render.py <media-file>", file=sys.stderr)
        return 2
    try:
        output = render_file(Path(argv[1]))
    except (ProbeError, TranscriptError, ScriptError, AlignError, CutError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(output.parent)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
