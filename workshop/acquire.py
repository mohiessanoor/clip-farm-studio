"""A URL becomes one local file before the probe."""

import subprocess
from pathlib import Path
from urllib.parse import urlparse

from config.loader import safe_subprocess_env
from workshop.sample import SampleError, require_english_speech
from workshop.ytdlp import failure_detail as ytdlp_failure_detail
from workshop.ytdlp import for_youtube as ytdlp_for_youtube

# A live channel has no last byte. One hour stays inside the 4 hour probe cap.
# The five clips are chosen from that hour.
_LIVE_DURATION = "01:00:00"
_LIVE_SECONDS = 60 * 60
# A finished video is capped at 1 hour 30. Longer VODs waste the 2 hour fuse.
_VOD_SECONDS = 90 * 60
# Twitch stamps a capture with the broadcast's clock, so the hour can begin at 2h16m and
# probe as 3h16m long. The raw name is not source.*, so only the rebased file is the source.
_LIVE_CAPTURE = "live_capture.mp4"


class AcquireError(Exception):
    """The URL did not become a local media file."""


def acquire_url(url: str, destination_dir: Path) -> Path:
    """Sample the speech, then capture. A non-English sample fails before the hour is spent.

    A Twitch live channel is checked, then captured for one hour. A Kick channel URL and a
    YouTube live URL are captured for one hour through yt-dlp. A finished video is one
    yt-dlp download, cut to the first 1 hour 30. When ``source.*`` is already in the tray
    (and not a ``.part``), that file is returned — no sample and no second download.
    """
    destination_dir.mkdir(parents=True, exist_ok=True)
    existing = _existing_source(destination_dir)
    if existing is not None:
        return existing
    try:
        require_english_speech(url, destination_dir)
    except SampleError as exc:
        raise AcquireError(str(exc)) from exc
    if _twitch_channel(url):
        _require_live(url)
        raw = destination_dir / _LIVE_CAPTURE
        _run(_streamlink_command(url, raw), "streamlink failed")
        _run(_rebase_command(raw, destination_dir / "source.mp4"), "ffmpeg failed")
        raw.unlink()
    elif _kick_channel(url):
        _run(_ytdlp_live_command(url, destination_dir), "yt-dlp failed")
    elif _kick_vod(url):
        raise AcquireError("Kick VODs are not acquired")
    elif _youtube_live(url):
        _run(ytdlp_for_youtube(_ytdlp_live_command(url, destination_dir)), "yt-dlp failed")
    elif _youtube_host(url):
        _run(ytdlp_for_youtube(_ytdlp_vod_command(url, destination_dir)), "yt-dlp failed")
    else:
        _run(_ytdlp_vod_command(url, destination_dir), "yt-dlp failed")
    return _one_file(destination_dir)


def _twitch_channel(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if host != "twitch.tv":
        return False
    parts = [part for part in parsed.path.split("/") if part]
    return len(parts) == 1 and parts[0] not in {"videos", "directory", "settings"}


def _kick_channel(url: str) -> bool:
    """A Kick channel slug is live. This studio does not acquire Kick VODs."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if host != "kick.com":
        return False
    parts = [part for part in parsed.path.split("/") if part]
    return len(parts) == 1


def _kick_vod(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if host != "kick.com":
        return False
    parts = [part for part in parsed.path.split("/") if part]
    return len(parts) >= 2 and parts[1].casefold() == "videos"


def _youtube_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    return host in {"youtube.com", "youtu.be", "m.youtube.com"}


def _youtube_live(url: str) -> bool:
    """Ask yt-dlp whether this watch URL is live right now. A finished video is False."""
    if not _youtube_host(url):
        return False
    try:
        completed = subprocess.run(
            ytdlp_for_youtube(["yt-dlp", "--no-playlist", "--print", "%(is_live)s", url]),
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=safe_subprocess_env(),
        )
    except FileNotFoundError as exc:
        raise AcquireError("yt-dlp is not installed") from exc
    if completed.returncode != 0:
        raise AcquireError(
            ytdlp_failure_detail(completed.stderr, completed.stdout, fallback="yt-dlp failed")
        )
    return _last_line(completed.stdout).casefold() == "true"


def _require_live(url: str) -> None:
    """Ask Streamlink for a playable URL. No file is written until that URL exists."""
    command = ["streamlink", "--stream-url", url, "best"]
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=safe_subprocess_env(),
        )
    except FileNotFoundError as exc:
        raise AcquireError("streamlink is not installed") from exc
    if completed.returncode != 0:
        detail = _last_line(completed.stderr) or _last_line(completed.stdout)
        raise AcquireError(detail or "streamlink failed")
    if not _playable(completed.stdout):
        raise AcquireError("no live stream to capture")


def _playable(blob: str | None) -> bool:
    line = _last_line(blob)
    return line.startswith("https://") or line.startswith("http://")


def _streamlink_command(url: str, destination: Path) -> list[str]:
    return [
        "streamlink",
        "--hls-duration",
        _LIVE_DURATION,
        "-o",
        str(destination),
        url,
        "best",
    ]


def _rebase_command(raw: Path, destination: Path) -> list[str]:
    # Without -copyts, a stream copy moves the first timestamp to zero. No re-encode.
    return ["ffmpeg", "-y", "-i", str(raw), "-c", "copy", str(destination)]


def _ytdlp_vod_command(url: str, destination_dir: Path) -> list[str]:
    return [
        "yt-dlp",
        "--no-playlist",
        "--download-sections",
        f"*0-{_VOD_SECONDS}",
        "-o",
        str(destination_dir / "source.%(ext)s"),
        "-f",
        "bv*[vcodec^=avc1][ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
        "--merge-output-format",
        "mp4",
        url,
    ]


def _ytdlp_live_command(url: str, destination_dir: Path) -> list[str]:
    # Live HLS has no download-sections. ffmpeg_o:-t stops the capture after one hour.
    # The strict avc1+mp4 format is often missing on live manifests, so height is the bound.
    return [
        "yt-dlp",
        "--no-playlist",
        "-o",
        str(destination_dir / "source.%(ext)s"),
        "-f",
        "bv*[height<=720]+ba/b",
        "--merge-output-format",
        "mp4",
        "--downloader",
        "ffmpeg",
        "--downloader-args",
        f"ffmpeg_o:-t {_LIVE_SECONDS}",
        url,
    ]


def _run(command: list[str], fallback: str) -> None:
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=safe_subprocess_env(),
        )
    except FileNotFoundError as exc:
        raise AcquireError(f"{command[0]} is not installed") from exc
    if completed.returncode != 0:
        # Streamlink writes "No playable streams found" on stdout. A bad byte
        # used to kill the stderr reader and leave this as the bare fallback.
        # yt-dlp's last line is often a progress crumb; prefer ERROR:.
        if command[0] == "yt-dlp":
            raise AcquireError(
                ytdlp_failure_detail(completed.stderr, completed.stdout, fallback=fallback)
            )
        detail = _last_line(completed.stderr) or _last_line(completed.stdout)
        raise AcquireError(detail or fallback)


def _last_line(blob: str | None) -> str:
    if not blob:
        return ""
    lines = [line.strip() for line in blob.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def _existing_source(destination_dir: Path) -> Path | None:
    files = [
        path
        for path in sorted(destination_dir.glob("source.*"))
        if path.is_file() and path.suffix != ".part"
    ]
    if len(files) == 1:
        return files[0]
    return None


def _one_file(destination_dir: Path) -> Path:
    found = _existing_source(destination_dir)
    if found is None:
        raise AcquireError("acquired file is missing")
    return found
