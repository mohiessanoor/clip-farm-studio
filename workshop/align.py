"""Stamp the script onto the wav. The aligner owns the clocks. The ears own the words."""

import wave
from pathlib import Path
from typing import Any

from workshop.extract import listen_windows
from workshop.transcript import Transcript, TranscriptError, Word, transcript_from_words, write_transcript

# English-only distill of large-v3. Same family as transcribe.py.
_MODEL_NAME = "distil-large-v3"
_SPOKEN_LANGUAGES = frozenset({"en"})
_DETECT_SECONDS = 30


class AlignError(Exception):
    """The script could not be aligned to the wav."""


_MODEL: Any = None


def _model() -> Any:
    global _MODEL
    if _MODEL is None:
        import stable_whisper

        _MODEL = stable_whisper.load_faster_whisper(
            _MODEL_NAME, device="cpu", compute_type="int8"
        )
    return _MODEL


def _detection_audio(wav_path: Path) -> Any:
    """First 30 seconds of the 16 kHz mono wav, as float samples."""
    import numpy as np

    with wave.open(str(wav_path), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2 or handle.getframerate() != 16000:
            raise AlignError("aligner expected 16 kHz mono wav")
        frames = handle.readframes(16000 * _DETECT_SECONDS)
    if not frames:
        raise AlignError("aligner wav is empty")
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / np.float32(32768.0)


def _spoken_language(wav_path: Path) -> str:
    language, _probability, _rest = _model().detect_language(_detection_audio(wav_path))
    if not isinstance(language, str) or language not in _SPOKEN_LANGUAGES:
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


def words_from_alignment(script_text: str, media_path: Path, duration_seconds: float) -> list[Word]:
    """Stamp one tile's words onto that tile's audio. Clocks are relative to the tile."""
    try:
        result = _model().align(
            str(media_path),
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


def shift_words(words: tuple[Word, ...] | list[Word], origin: float) -> tuple[Word, ...]:
    return tuple(Word(start=word.start + origin, end=word.end + origin, text=word.text) for word in words)


def _seam_key(text: str) -> str:
    """Two tiles hear the same word with different case or punctuation. The letters are the checksum."""
    return "".join(char for char in text.casefold() if char.isalnum())


def drop_seam_duplicates(
    kept: tuple[Word, ...],
    incoming: tuple[Word, ...],
    previous_slice: tuple[float, float] | None,
) -> tuple[tuple[Word, ...], tuple[Word, ...]]:
    """Drop words whose absolute span already sits in the previous tile. Text is the checksum."""
    if previous_slice is None:
        return kept, incoming
    prev_start, prev_end = previous_slice
    extra: list[Word] = []
    for word in incoming:
        if word.start >= prev_start and word.end <= prev_end:
            overlaps = tuple(item for item in kept if item.start < word.end and word.start < item.end)
            if not overlaps or not any(
                _seam_key(item.text) == _seam_key(word.text) for item in overlaps
            ):
                raise AlignError("seam checksum mismatch")
            continue
        extra.append(word)
    return kept, tuple(extra)


def align_script(
    parts: tuple[str, ...],
    clip_paths: list[Path],
    wav_path: Path,
    duration_seconds: float,
    destination_dir: Path,
) -> Transcript:
    if not parts or len(parts) != len(clip_paths):
        raise AlignError("listen tiles and scripts do not match")
    windows = listen_windows(duration_seconds)
    if len(windows) != len(clip_paths):
        raise AlignError("listen tiles and windows do not match")
    language = _spoken_language(wav_path)
    kept: list[Word] = []
    previous: tuple[float, float] | None = None
    for text, clip_path, window in zip(parts, clip_paths, windows, strict=True):
        origin, length = window
        relative = words_from_alignment(text, clip_path, length)
        _, extra = drop_seam_duplicates(tuple(kept), shift_words(relative, origin), previous)
        kept.extend(extra)
        previous = (origin, origin + length)
    try:
        transcript = transcript_from_words(kept, duration_seconds, language=language)
    except TranscriptError as exc:
        raise AlignError(str(exc)) from exc
    write_transcript(transcript, destination_dir)
    return transcript
