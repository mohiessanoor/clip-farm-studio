"""Burn the opening hook on a clip. The transcript still owns the clocks."""

import re
import subprocess
from pathlib import Path

_HOOK_SECONDS = 3
_MAX_CHARS = 72
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_FONTS = (
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
)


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
