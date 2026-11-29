"""Stand-in author (Whisper writes words). Not on the happy path. Option B: script.py + align.py."""

from pathlib import Path

from faster_whisper import WhisperModel

from workshop.transcript import Transcript, Word, transcript_from_words, write_transcript

_MODEL: WhisperModel | None = None


def _model() -> WhisperModel:
    global _MODEL
    if _MODEL is None:
        # English-only distill of large-v3. Better words than small; no other-language tokens.
        _MODEL = WhisperModel("distil-large-v3", device="cpu", compute_type="int8")
    return _MODEL


def words_from_whisper(wav_path: Path, duration_seconds: float) -> tuple[list[Word], str | None]:
    segments, info = _model().transcribe(str(wav_path), word_timestamps=True, language="en")
    words: list[Word] = []
    for segment in segments:
        parts = segment.words or ()
        if not parts:
            text = (segment.text or "").strip()
            if not text:
                continue
            start = max(0.0, float(segment.start))
            end = min(float(segment.end), duration_seconds)
            if end < start:
                continue
            words.append(Word(start=start, end=end, text=text))
            continue
        for part in parts:
            text = (part.word or "").strip()
            if not text:
                continue
            start = max(0.0, float(part.start))
            end = min(float(part.end), duration_seconds)
            if end < start:
                continue
            words.append(Word(start=start, end=end, text=text))
    return words, info.language


def transcribe_wav(wav_path: Path, duration_seconds: float, destination_dir: Path) -> Transcript:
    words, language = words_from_whisper(wav_path, duration_seconds)
    transcript = transcript_from_words(words, duration_seconds, language)
    write_transcript(transcript, destination_dir)
    return transcript
