"""Cut one mp4 per legal span. The full-length burn is not a clip."""

import subprocess
from pathlib import Path

from domain.clip import Clip
from workshop.spans import Span


class CutError(Exception):
    """ffmpeg could not write a clip, or no span was legal."""


def cut_clips(media_path: Path, spans: tuple[Span, ...], destination_dir: Path) -> tuple[Clip, ...]:
    if not spans:
        raise CutError("no clip survived the cut rules")
    clip_dir = destination_dir / "clips"
    clip_dir.mkdir(parents=True, exist_ok=True)
    clips: list[Clip] = []
    for index, span in enumerate(spans):
        destination = clip_dir / f"clip_{index:03d}.mp4"
        _run_ffmpeg(media_path, span, destination)
        clips.append(Clip(start=span.start, end=span.end, text=span.text, path=destination))
    return tuple(clips)


def _run_ffmpeg(media_path: Path, span: Span, destination: Path) -> None:
    completed = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(media_path),
            "-ss",
            f"{span.start:.3f}",
            "-to",
            f"{span.end:.3f}",
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(destination),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "ffmpeg failed"
        raise CutError(detail)
