"""Transcript contract: what was said, and when. Whisper is not in this module yet."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path


class TranscriptError(Exception):
    """A word's times are illegal, or the transcript cannot be written."""


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str

    def __post_init__(self) -> None:
        if self.start < 0:
            raise TranscriptError("word start is negative")
        if self.end < self.start:
            raise TranscriptError("word end is before start")
        if not self.text.strip():
            raise TranscriptError("word text is empty")


@dataclass(frozen=True)
class Transcript:
    words: tuple[Word, ...]
    language: str | None = None


def transcript_from_words(
    words: list[Word],
    duration_seconds: float,
    language: str | None = None,
) -> Transcript:
    if duration_seconds <= 0:
        raise TranscriptError("missing duration")
    checked: list[Word] = []
    for word in words:
        if word.end > duration_seconds:
            raise TranscriptError("word end is past duration")
        checked.append(word)
    return Transcript(words=tuple(checked), language=language)


def write_transcript(transcript: Transcript, destination_dir: Path) -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / "transcript.json"
    destination.write_text(
        json.dumps(asdict(transcript), indent=2) + "\n", encoding="utf-8"
    )
    return destination
