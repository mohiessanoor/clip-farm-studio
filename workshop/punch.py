"""A 1.05 punch-in every four seconds. The transcript still owns the clocks."""

import subprocess
from pathlib import Path

from workshop.probe import Probe, ProbeError, probe_from_report, read_ffprobe

_PERIOD_SECONDS = 4
_HOLD_SECONDS = 0.4
_ZOOM = 1.05


def zoompan_filter(width: int, height: int, fps: float) -> str:
    """Center punch-in on a short beat, then identity, repeating every four seconds."""
    period = max(1, round(fps * _PERIOD_SECONDS))
    hold = max(1, round(fps * _HOLD_SECONDS))
    size = f"{width - width % 2}x{height - height % 2}"
    return (
        "zoompan="
        f"z='if(lt(mod(on,{period}),{hold}),{_ZOOM},1)':"
        "x='iw/2-(iw/zoom/2)':"
        "y='ih/2-(ih/zoom/2)':"
        "d=1:"
        f"s={size}:"
        f"fps={fps}"
    )


def punch_argv(source: Path, destination: Path, width: int, height: int, fps: float) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-i",
        str(source),
        "-vf",
        zoompan_filter(width, height, fps),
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


def punch_clip(path: Path) -> None:
    """Replace the file when zoompan succeeds. Leave it when it does not."""
    if not path.is_file():
        return
    try:
        probe = _probe_clip(path)
    except ProbeError:
        return
    fps = probe.frame_rate.num / probe.frame_rate.den
    if fps <= 0 or probe.width < 2 or probe.height < 2:
        return
    punched = path.with_name(f"{path.stem}.punch{path.suffix}")
    completed = subprocess.run(
        punch_argv(path, punched, probe.width, probe.height, fps),
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0 or not punched.is_file():
        if punched.is_file():
            punched.unlink()
        return
    punched.replace(path)


def _probe_clip(path: Path) -> Probe:
    return probe_from_report(read_ffprobe(path))
