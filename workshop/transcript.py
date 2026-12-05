"""Write a checked transcript. The words themselves live in domain.transcript."""

import json
from dataclasses import asdict
from pathlib import Path

from domain.transcript import Transcript, TranscriptError, Word, transcript_from_words

__all__ = ["Transcript", "TranscriptError", "Word", "transcript_from_words", "write_transcript"]

def write_transcript(transcript: Transcript, destination_dir: Path) -> Path:
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / "transcript.json"
    destination.write_text(
        json.dumps(asdict(transcript), indent=2) + "\n", encoding="utf-8"
    )
    return destination
