"""Where the media lives. A path under the studio root, or an http(s) URL."""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse


class SourceError(Exception):
    """The path escaped the media root, or the URL is not http(s)."""


@dataclass(frozen=True)
class PathSource:
    path: Path

    def __post_init__(self) -> None:
        if not self.path.is_absolute():
            raise SourceError("path is not absolute")


@dataclass(frozen=True)
class UrlSource:
    url: str

    def __post_init__(self) -> None:
        if not self.url.strip():
            raise SourceError("url is empty")


Source = PathSource | UrlSource


def path_source(raw: Path, media_root: Path) -> PathSource:
    root = media_root.resolve()
    candidate = raw if raw.is_absolute() else root / raw
    path = candidate.resolve()
    if not path.is_relative_to(root):
        raise SourceError("path is outside media root")
    return PathSource(path=path)


def url_source(raw: str) -> UrlSource:
    text = raw.strip()
    if not text:
        raise SourceError("url is empty")
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise SourceError("url is not http(s)")
    if not parsed.hostname:
        raise SourceError("url has no host")
    return UrlSource(url=text)
