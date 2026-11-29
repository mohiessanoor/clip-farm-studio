"""One clock: words plus the signals that exist. Not a cut list."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from domain.signal import Signal, signal_snapshot
from workshop.transcript import Transcript


@dataclass(frozen=True)
class AnnotatedScript:
    transcript: Transcript
    signals: tuple[Signal, ...]


def annotated_script(
    transcript: Transcript,
    signals: tuple[Signal, ...],
) -> AnnotatedScript:
    """Lay every signal on the transcript clock. A missing spine is an empty column."""
    ordered = tuple(sorted(signals, key=lambda signal: (signal.start, signal.kind.value)))
    return AnnotatedScript(transcript=transcript, signals=ordered)


def annotated_snapshot(script: AnnotatedScript) -> dict[str, object]:
    return {
        "words": [asdict(word) for word in script.transcript.words],
        "signals": [signal_snapshot(signal) for signal in script.signals],
    }


def write_annotated(script: AnnotatedScript, tray: Path) -> Path:
    tray.mkdir(parents=True, exist_ok=True)
    destination = tray / "annotated.json"
    destination.write_text(json.dumps(annotated_snapshot(script), indent=2) + "\n", encoding="utf-8")
    return destination
