"""Simple SRT from a transcript, then one ffmpeg burn-in. Not kinetic .ass."""

import subprocess
from dataclasses import dataclass
from pathlib import Path

from config.loader import safe_subprocess_env
from workshop.transcript import Transcript, Word


##global constants for the program. if changes are needed, change here and in the program. easy. anything hard coded teh same way. business rules.
MAX_WORDS_PER_CUE = 10
MIN_GAP_BETWEEN_CUES = 0.45


class BurnError(Exception):
    """SRT or ffmpeg burn-in failed."""


@dataclass(frozen=True)
class Cue:
    """One on-screen line. Typesetting row, not a tray artifact."""

    start: float
    end: float
    text: str

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise BurnError("cue end is not after start")
        if not self.text.strip():
            raise BurnError("cue text is empty")


def srt_timestamp(seconds: float) -> str:
    if seconds < 0:
        seconds = 0
    total_ms = int(round(seconds * 1000))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"

#subtitle boundaries

def cues_from_words(words: tuple[Word, ...]) -> list[Cue]:
    """Pack words into lines. A pause > 0.45s or 10 words starts a new cue."""
    cues: list[Cue] = []
    chunk: list[Word] = []
    for word in words:
        if chunk:
            gap = word.start - chunk[-1].end
            if gap > MIN_GAP_BETWEEN_CUES or len(chunk) >= MAX_WORDS_PER_CUE:
                cues.append(_cue(chunk))
                chunk = []
        chunk.append(word)
    if chunk:
        cues.append(_cue(chunk))
    return cues


def _cue(chunk: list[Word]) -> Cue:
    start = chunk[0].start
    end = max(word.end for word in chunk)
    if end <= start:
        end = start + 0.05
    text = " ".join(word.text for word in chunk)
    return Cue(start=start, end=end, text=text)


def write_srt(transcript: Transcript, destination_dir: Path) -> Path:
    destination = destination_dir / "captions.srt"
    lines: list[str] = []
    for index, cue in enumerate(cues_from_words(transcript.words), start=1):
        lines.append(str(index))
        lines.append(f"{srt_timestamp(cue.start)} --> {srt_timestamp(cue.end)}")
        lines.append(cue.text)
        lines.append("")
    destination.write_text("\n".join(lines), encoding="utf-8")
    return destination


def burn_captions(video_path: Path, transcript: Transcript, destination_dir: Path) -> Path:
    if not transcript.words:
        raise BurnError("missing transcript words")
    srt_path = write_srt(transcript, destination_dir)
    output = destination_dir / "captioned.mp4"
    # subtitles= uses a relative posix path so Windows drive-colon does not break the filter.
    filtergraph = f"subtitles={srt_path.as_posix()}"
    completed = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vf",
            filtergraph,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            str(output),
        ],
        check=False,
        capture_output=True,
        text=True,
        env=safe_subprocess_env(),
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "ffmpeg failed"
        raise BurnError(detail)
    return output
