"""A short sample answers the language door before the hour is spent."""

import subprocess
from pathlib import Path
from urllib.parse import urlparse

from config.loader import safe_subprocess_env
from workshop.align import AlignError, spoken_language
from workshop.ytdlp import failure_detail as ytdlp_failure_detail
from workshop.ytdlp import for_youtube as ytdlp_for_youtube

# Long enough for a whisper detect. Short enough that a wrong language costs little.
_SAMPLE_SECONDS = "00:00:45"
_SAMPLE_STEM = "language_sample"
_SAMPLE_WAV = "language_sample.wav"


class SampleError(Exception):
    """The sample could not prove English speech."""


def require_english_speech(url: str, destination_dir: Path) -> None:
    """Capture under a minute of audio. Refuse a non-English show before the full cook.

    Sample files are not named source.*, so a later acquire still sees one source file.
    """
    destination_dir.mkdir(parents=True, exist_ok=True)
    media_pattern = destination_dir / f"{_SAMPLE_STEM}.%(ext)s"
    wav = destination_dir / _SAMPLE_WAV
    try:
        if _twitch_channel(url):
            media = destination_dir / f"{_SAMPLE_STEM}.mp4"
            _run(
                [
                    "streamlink",
                    "--hls-duration",
                    _SAMPLE_SECONDS,
                    "-o",
                    str(media),
                    url,
                    "best",
                ],
                "streamlink failed",
            )
        elif _youtube_host(url):
            _run(ytdlp_for_youtube(_ytdlp_sample(url, media_pattern)), "yt-dlp failed")
            media = _one_sample(destination_dir)
        else:
            _run(_ytdlp_sample(url, media_pattern), "yt-dlp failed")
            media = _one_sample(destination_dir)
        _run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(media),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                str(wav),
            ],
            "ffmpeg failed",
        )
        try:
            spoken_language(wav)
        except AlignError as exc:
            raise SampleError(str(exc)) from exc
    finally:
        for path in destination_dir.glob(f"{_SAMPLE_STEM}.*"):
            if path.is_file():
                path.unlink()
        if wav.exists():
            wav.unlink()


def _twitch_channel(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    if host != "twitch.tv":
        return False
    parts = [part for part in parsed.path.split("/") if part]
    return len(parts) == 1 and parts[0] not in {"videos", "directory", "settings"}


def _youtube_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    return host in {"youtube.com", "youtu.be", "m.youtube.com"}


def _ytdlp_sample(url: str, destination: Path) -> list[str]:
    # A live URL has no sections. ffmpeg_o:-t covers live and finished: stop after 45s.
    return [
        "yt-dlp",
        "--no-playlist",
        "-o",
        str(destination),
        "-f",
        "ba/b",
        "--downloader",
        "ffmpeg",
        "--downloader-args",
        "ffmpeg_o:-t 45",
        url,
    ]


def _one_sample(destination_dir: Path) -> Path:
    files = [
        path
        for path in sorted(destination_dir.glob(f"{_SAMPLE_STEM}.*"))
        if path.is_file() and path.suffix != ".part" and path.name != _SAMPLE_WAV
    ]
    if len(files) != 1:
        raise SampleError("language sample is missing")
    return files[0]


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
        raise SampleError(f"{command[0]} is not installed") from exc
    if completed.returncode != 0:
        if command[0] == "yt-dlp":
            raise SampleError(
                ytdlp_failure_detail(completed.stderr, completed.stdout, fallback=fallback)
            )
        lines = [
            line.strip()
            for line in ((completed.stderr or "") + "\n" + (completed.stdout or "")).splitlines()
            if line.strip()
        ]
        raise SampleError(lines[-1] if lines else fallback)
