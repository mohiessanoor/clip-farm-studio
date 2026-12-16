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


def cues_for_clip(words: tuple[Word, ...], start: float, end: float) -> list[Cue]:
    """Words inside the span, on the clip clock. The clip's first frame is zero."""
    shifted = tuple(
        Word(start=word.start - start, end=word.end - start, text=word.text)
        for word in words
        if word.start >= start and word.end <= end and word.end > word.start
    )
    return cues_from_words(shifted)


def write_cues(cues: list[Cue], destination: Path) -> Path:
    lines: list[str] = []
    for index, cue in enumerate(cues, start=1):
        lines.append(str(index))
        lines.append(f"{srt_timestamp(cue.start)} --> {srt_timestamp(cue.end)}")
        lines.append(cue.text)
        lines.append("")
    destination.write_text("\n".join(lines), encoding="utf-8")
    return destination


def write_srt(transcript: Transcript, destination_dir: Path) -> Path:
    return write_cues(cues_from_words(transcript.words), destination_dir / "captions.srt")


# Alignment 5 is the middle of the frame. The hook banner stays at the top.
_CENTER = (
    "Alignment=5,Fontsize=42,PrimaryColour=&H00FFFFFF&,"
    "OutlineColour=&H00000000&,BorderStyle=1,Outline=3,Shadow=0"
)


def center_filter(srt: Path) -> str:
    escaped = str(srt).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    return f"subtitles='{escaped}':force_style='{_CENTER}'"


def burn_centered(video: Path, words: tuple[Word, ...], start: float, end: float) -> None:
    """Burn this span's words in the middle. Leave the file when the paint fails."""
    if not video.is_file():
        return
    cues = cues_for_clip(words, start, end)
    if not cues:
        return
    srt = video.with_suffix(".srt")
    write_cues(cues, srt)
    painted = video.with_name(f"{video.stem}.caption{video.suffix}")
    completed = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video),
            "-vf",
            center_filter(srt),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(painted),
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=safe_subprocess_env(),
    )
    if completed.returncode != 0 or not painted.is_file():
        if painted.is_file():
            painted.unlink()
        return
    painted.replace(video)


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
