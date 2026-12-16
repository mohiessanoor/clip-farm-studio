"""Where one job keeps its files. The folder name is readable; the id stays unique."""

from pathlib import Path
from urllib.parse import parse_qs, urlparse

from domain.source import PathSource, Source, UrlSource

_SLUG_LIMIT = 40


def stream_slug(raw: str) -> str:
    """Filesystem-safe channel or show name. Empty when nothing usable remains."""
    cleaned = "".join(char if char.isalnum() else "_" for char in raw.strip())
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned.strip("_").casefold()[:_SLUG_LIMIT]


def label_from_url(url: str) -> str:
    """Best effort stream name from a platform URL when the book has no creator."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").casefold()
    parts = [part for part in parsed.path.split("/") if part]
    if "twitch.tv" in host:
        if parts and parts[0].casefold() == "videos":
            return parts[1] if len(parts) > 1 else ""
        return parts[0] if parts else ""
    if "kick.com" in host:
        return parts[0] if parts else ""
    if "youtu.be" in host:
        return parts[0] if parts else ""
    if "youtube.com" in host:
        video = parse_qs(parsed.query).get("v", [""])[0]
        if video:
            return video
        if parts and parts[0].casefold() in {"live", "channel", "@"}:
            return parts[1] if len(parts) > 1 else ""
        if parts and parts[0].startswith("@"):
            return parts[0]
    return ""


def label_from_source(source: Source) -> str:
    if isinstance(source, UrlSource):
        return label_from_url(source.url)
    if isinstance(source, PathSource):
        return source.path.stem
    return ""


def render_tray(job_id: str, stream: str | None = None) -> Path:
    """`out/render_{stream}_{jobId}` when a stream name exists, else `out/render_{jobId}`."""
    slug = stream_slug(stream or "")
    name = f"render_{slug}_{job_id}" if slug else f"render_{job_id}"
    return (Path("out") / name).resolve()
