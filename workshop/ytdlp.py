"""How yt-dlp names a failure, and where YouTube cookies / JS runtimes live."""

import re
import shutil
from pathlib import Path

# Extractor crumbs look like "[youtube] id: Downloading visionos player API JSON".
_PROGRESS = re.compile(
    r"(?i)"
    r"("
    r"^\[download\]"
    r"|^\[info\]"
    r"|: Downloading "
    r")"
)

# yt-dlp enables only deno by default; node must be named when deno is absent.
_JS_RUNTIMES = ("deno", "node")


def failure_detail(
    stderr: str | None,
    stdout: str | None,
    *,
    fallback: str = "yt-dlp failed",
) -> str:
    """Prefer an ERROR: line. Skip download progress. Last useful line otherwise."""
    lines = [
        line.strip()
        for line in f"{stderr or ''}\n{stdout or ''}".splitlines()
        if line.strip()
    ]
    errors = [line for line in lines if line.startswith("ERROR:")]
    if errors:
        return errors[-1]
    useful = [line for line in lines if _PROGRESS.search(line) is None]
    if useful:
        return useful[-1]
    return lines[-1] if lines else fallback


def cookies_file() -> Path | None:
    """Netscape cookie jar for YouTube. Missing file means anonymous yt-dlp.

    The path is resolved via ``config.loader.youtube_cookies_file`` (pop), not by
    reading ``YOUTUBE_COOKIES_FILE`` from ``os.environ`` in this module.
    """
    from config.loader import youtube_cookies_file

    return youtube_cookies_file()


def js_runtime() -> str | None:
    """Highest-priority JS runtime on PATH that yt-dlp can use for player challenges."""
    for name in _JS_RUNTIMES:
        if shutil.which(name):
            return name
    return None


def with_cookies(command: list[str]) -> list[str]:
    """Insert ``--cookies`` after ``yt-dlp`` when a jar exists."""
    path = cookies_file()
    if path is None or not command or command[0] != "yt-dlp":
        return command
    return [command[0], "--cookies", str(path.resolve()), *command[1:]]


def with_js_runtime(command: list[str]) -> list[str]:
    """Insert ``--js-runtimes`` after ``yt-dlp`` when deno or node is on PATH."""
    runtime = js_runtime()
    if runtime is None or not command or command[0] != "yt-dlp":
        return command
    return [command[0], "--js-runtimes", runtime, *command[1:]]


def for_youtube(command: list[str]) -> list[str]:
    """Cookies plus a JS runtime for YouTube sample / acquire / live probes."""
    return with_cookies(with_js_runtime(command))
