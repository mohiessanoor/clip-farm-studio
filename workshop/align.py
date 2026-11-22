"""Stamp the script onto the wav. The aligner owns the clocks. The ears own the words."""

import wave
from pathlib import Path

import numpy as np
import stable_whisper

from workshop.transcript import Transcript, TranscriptError, Word, transcript_from_words, write_transcript

# Multilingual small. small.en has no Japanese tokens.
_MODEL_NAME = "small"
_SPOKEN_LANGUAGES = frozenset({"en", "ja"})
_DETECT_SECONDS = 30


class AlignError(Exception):
    """The script could not be aligned to the wav."""


_MODEL = None


def _model():
    global _MODEL
    if _MODEL is None:
        _MODEL = stable_whisper.load_faster_whisper(
            _MODEL_NAME, device="cpu", compute_type="int8"
        )
    return _MODEL


def _detection_audio(wav_path: Path) -> np.ndarray:
    """First 30 seconds of the 16 kHz mono wav, as float samples."""
    with wave.open(str(wav_path), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2 or handle.getframerate() != 16000:
            raise AlignError("aligner expected 16 kHz mono wav")
        frames = handle.readframes(16000 * _DETECT_SECONDS)
    if not frames:
        raise AlignError("aligner wav is empty")
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def _spoken_language(wav_path: Path) -> str:
    language, _probability, _rest = _model().detect_language(_detection_audio(wav_path))
    if language not in _SPOKEN_LANGUAGES:
        raise AlignError(f"spoken language is {language}")
    return language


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


def words_from_alignment(script_text: str, wav_path: Path, duration_seconds: float) -> tuple[list[Word], str]:
    language = _spoken_language(wav_path)
    try:
        result = _model().align(
            str(wav_path),
            script_text,
            language=language,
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
    return words, language


def align_script(
    script_text: str,
    wav_path: Path,
    duration_seconds: float,
    destination_dir: Path,
) -> Transcript:
    words, language = words_from_alignment(script_text, wav_path, duration_seconds)
    try:
        transcript = transcript_from_words(words, duration_seconds, language=language)
    except TranscriptError as exc:
        raise AlignError(str(exc)) from exc
    write_transcript(transcript, destination_dir)
    return transcript
