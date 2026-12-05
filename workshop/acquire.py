"""A URL becomes one local file before the probe."""

import subprocess
from pathlib import Path
from urllib.parse import urlparse

from config.loader import safe_subprocess_env


class AcquireError(Exception):
    """The URL did not become a local media file."""


# A live channel has no last byte. Ten minutes stays inside the 4 hour probe cap
# and leaves room for one legal clip.
_LIVE_DURATION = "00:10:00"


def acquire_url(url: str, destination_dir: Path) -> Path:
    """A live channel is captured for a fixed stretch. A finished video is one yt-dlp download."""
    destination_dir.mkdir(parents=True, exist_ok=True)
    if _live_channel(url):
        _run(_streamlink_command(url, destination_dir), "streamlink failed")
    else:
        _run(_ytdlp_command(url, destination_dir), "yt-dlp failed")
    return _one_file(destination_dir)


def _live_channel(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if host != "twitch.tv":
        return False
    parts = [part for part in parsed.path.split("/") if part]
    return len(parts) == 1 and parts[0] not in {"videos", "directory", "settings"}


def _streamlink_command(url: str, destination_dir: Path) -> list[str]:
    return [
        "streamlink",
        "--hls-duration",
        _LIVE_DURATION,
        "-o",
        str(destination_dir / "source.mp4"),
        url,
        "best",
    ]


def _ytdlp_command(url: str, destination_dir: Path) -> list[str]:
    return [
        "yt-dlp",
        "--no-playlist",
        "-o",
        str(destination_dir / "source.%(ext)s"),
        "-f",
        "bv*[vcodec^=avc1][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "--merge-output-format",
        "mp4",
        url,
    ]


def _run(command: list[str], fallback: str) -> None:
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            env=safe_subprocess_env(),
        )
    except FileNotFoundError as exc:
        raise AcquireError(f"{command[0]} is not installed") from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip().splitlines()
        raise AcquireError(detail[-1] if detail else fallback)


def _one_file(destination_dir: Path) -> Path:
    files = [
        path
        for path in sorted(destination_dir.glob("source.*"))
        if path.is_file() and path.suffix != ".part"
    ]
    if len(files) != 1:
        raise AcquireError("acquired file is missing")
    return files[0]
