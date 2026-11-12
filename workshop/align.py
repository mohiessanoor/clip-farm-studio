"""Stamp Gemini's script onto the wav. Whisper-family alignment owns clocks, not words."""

from pathlib import Path

import stable_whisper

from workshop.transcript import Transcript, TranscriptError, Word, transcript_from_words, write_transcript


class AlignError(Exception):
    """The script could not be aligned to the wav."""


_MODEL = None


def _model():
    global _MODEL
    if _MODEL is None:
        _MODEL = stable_whisper.load_faster_whisper(
            "small.en", device="cpu", compute_type="int8"
        )
    return _MODEL


def _word_clocks(part: object, duration_seconds: float) -> tuple[float, float] | None:
    start_raw = getattr(part, "start", None)
    end_raw = getattr(part, "end", None)
    if start_raw is None or end_raw is None:
        return None
    start = max(0.0, float(start_raw))
    end = min(float(end_raw), duration_seconds)
    if end < start:
        return None
    return start, end


def words_from_alignment(script_text: str, wav_path: Path, duration_seconds: float) -> list[Word]:
    try:
        result = _model().align(
            str(wav_path),
            script_text,
            language="en",
        )
    except Exception as exc:
        raise AlignError("aligner failed") from exc
    words: list[Word] = []
    parts = result.all_words() if hasattr(result, "all_words") else ()
    for part in parts:
        text = str(getattr(part, "word", "") or getattr(part, "text", "")).strip()
        if not text:
            continue
        clocks = _word_clocks(part, duration_seconds)
        if clocks is None:
            continue
        start, end = clocks
        words.append(Word(start=start, end=end, text=text))
    if not words:
        raise AlignError("aligner returned no word times")
    return words


def align_script(
    script_text: str,
    wav_path: Path,
    duration_seconds: float,
    destination_dir: Path,
) -> Transcript:
    words = words_from_alignment(script_text, wav_path, duration_seconds)
    try:
        transcript = transcript_from_words(words, duration_seconds, language="en")
    except TranscriptError as exc:
        raise AlignError(str(exc)) from exc
    write_transcript(transcript, destination_dir)
    return transcript
