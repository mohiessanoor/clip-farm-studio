"""CLI door: probe, extract, Gemini script, align, burn-in."""

import sys
import uuid
from pathlib import Path

from workshop.align import AlignError, align_script
from workshop.captions import BurnError, burn_captions
from workshop.probe import ProbeError, extract_audio, extract_listen_clips, write_probe
from workshop.script import ScriptError, script_from_clips
from workshop.transcript import TranscriptError


def render_file(path: Path) -> Path:
    """Run the workshop for one local file. Returns the burned mp4."""
    if not path.is_file():
        raise ProbeError(f"not a file: {path}")
    tray = Path("out") / f"render_{uuid.uuid4().hex}"
    probe = write_probe(path, tray)
    wav = extract_audio(path, tray, probe)
    clips = extract_listen_clips(wav, tray)
    script = script_from_clips(clips, tray)
    transcript = align_script(script.text, wav, probe.duration_seconds, tray)
    return burn_captions(path, transcript, tray)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: render.py <media-file>", file=sys.stderr)
        return 2
    try:
        output = render_file(Path(argv[1]))
    except (ProbeError, TranscriptError, ScriptError, AlignError, BurnError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(output.parent)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
