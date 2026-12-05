"""Polish passes on a clip file: auto-editor, drawtext hook, zoompan. The transcript still owns the clocks."""

import re
import subprocess
from pathlib import Path

from config.loader import safe_subprocess_env
from workshop.probe import Probe, ProbeError, probe_from_report, read_ffprobe

_THRESHOLD = "0.06"
_MARGIN = "0.12s"
_HOOK_SECONDS = 3
_MAX_CHARS = 72
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_FONTS = (
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
)
_PERIOD_SECONDS = 4
_HOLD_SECONDS = 0.4
_ZOOM = 1.05


def tighten_argv(source: Path, destination: Path) -> list[str]:
    return [
        "auto-editor",
        str(source),
        "--edit",
        f"audio:threshold={_THRESHOLD}",
        "--margin",
        _MARGIN,
        "--no-open",
        "-o",
        str(destination),
    ]


def tighten_clip(path: Path) -> None:
    """Replace the file in place when auto-editor succeeds. Leave it when it does not."""
    if not path.is_file():
        return
    tightened = path.with_name(f"{path.stem}.tight{path.suffix}")
    completed = subprocess.run(
        tighten_argv(path, tightened),
        check=False,
        capture_output=True,
        text=True,
        env=safe_subprocess_env(),
    )
    if completed.returncode != 0 or not tightened.is_file():
        if tightened.is_file():
            tightened.unlink()
        return
    tightened.replace(path)


def hook_from_script(script: str) -> str:
    """The first sentence of the highlight. A longer line is cut to a banner."""
    cleaned = " ".join(script.split())
    if not cleaned:
        return ""
    sentence = _SENTENCE.split(cleaned, maxsplit=1)[0].strip()
    if len(sentence) <= _MAX_CHARS:
        return sentence
    trimmed = sentence[:_MAX_CHARS].rsplit(" ", 1)[0].strip()
    return trimmed or sentence[:_MAX_CHARS]


def bold_font() -> Path | None:
    for font in _FONTS:
        if font.is_file():
            return font
    return None


def drawtext_filter(text: str, font: Path) -> str:
    fontfile = str(font).replace("\\", "/").replace(":", r"\:")
    return (
        "drawtext="
        f"fontfile={fontfile}:"
        f"text='{_escape(text)}':"
        "fontsize=48:"
        "fontcolor=white:"
        "borderw=4:"
        "bordercolor=black:"
        "box=1:"
        "boxcolor=black@0.55:"
        "boxborderw=16:"
        "x=(w-text_w)/2:"
        "y=h*0.08:"
        f"enable='lt(t,{_HOOK_SECONDS})'"
    )


def banner_argv(source: Path, destination: Path, text: str, font: Path) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-i",
        str(source),
        "-vf",
        drawtext_filter(text, font),
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(destination),
    ]


def overlay_hook(path: Path, script: str) -> None:
    """Paint the hook for the first three seconds. Leave the file when paint fails."""
    hook = hook_from_script(script)
    font = bold_font()
    if not hook or font is None or not path.is_file():
        return
    painted = path.with_name(f"{path.stem}.banner{path.suffix}")
    completed = subprocess.run(
        banner_argv(path, painted, hook, font),
        check=False,
        capture_output=True,
        text=True,
        env=safe_subprocess_env(),
    )
    if completed.returncode != 0 or not painted.is_file():
        if painted.is_file():
            painted.unlink()
        return
    painted.replace(path)


def _escape(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("'", r"\'")
        .replace(":", r"\:")
        .replace("%", r"\%")
    )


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
        env=safe_subprocess_env(),
    )
    if completed.returncode != 0 or not punched.is_file():
        if punched.is_file():
            punched.unlink()
        return
    punched.replace(path)


def _probe_clip(path: Path) -> Probe:
    return probe_from_report(read_ffprobe(path))
