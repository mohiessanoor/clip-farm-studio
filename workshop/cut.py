"""Cut one mp4 per legal span. The full-length burn is not a clip."""

import subprocess
from pathlib import Path

from config.loader import safe_subprocess_env
from domain.clip import Clip
from domain.span import Span
from workshop.polish import overlay_hook
from workshop.layout import StackLayout, stack_filter
from workshop.polish import punch_clip
from workshop.polish import tighten_clip


class CutError(Exception):
    """ffmpeg could not write a clip, or no span was legal."""


def cut_clips(
    media_path: Path,
    spans: tuple[Span, ...],
    destination_dir: Path,
    layout: StackLayout | None = None,
) -> tuple[Clip, ...]:
    if not spans:
        raise CutError("no clip survived the cut rules")
    clip_dir = destination_dir / "clips"
    clip_dir.mkdir(parents=True, exist_ok=True)
    clips: list[Clip] = []
    for index, span in enumerate(spans):
        destination = clip_dir / f"clip_{index:03d}.mp4"
        _run_ffmpeg(media_path, span, destination, layout)
        tighten_clip(destination)
        overlay_hook(destination, span.text)
        punch_clip(destination)
        clips.append(Clip(start=span.start, end=span.end, text=span.text, path=destination))
    return tuple(clips)


def cut_argv(
    media_path: Path,
    span: Span,
    destination: Path,
    layout: StackLayout | None = None,
) -> list[str]:
    argv = [
        "ffmpeg",
        "-y",
        "-i",
        str(media_path),
        "-ss",
        f"{span.start:.3f}",
        "-to",
        f"{span.end:.3f}",
    ]
    if layout is None:
        argv.extend(["-map", "0:v:0", "-map", "0:a:0"])
    else:
        argv.extend(["-filter_complex", stack_filter(layout), "-map", "[v]", "-map", "0:a:0"])
    argv.extend(
        [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(destination),
        ]
    )
    return argv


def _run_ffmpeg(
    media_path: Path,
    span: Span,
    destination: Path,
    layout: StackLayout | None = None,
) -> None:
    completed = subprocess.run(
        cut_argv(media_path, span, destination, layout),
        check=False,
        capture_output=True,
        text=True,
        env=safe_subprocess_env(),
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "ffmpeg failed"
        raise CutError(detail)
