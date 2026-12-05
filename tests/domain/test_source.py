from pathlib import Path

import pytest

from domain.source import SourceError, UrlSource, path_source, url_source


def test_relative_path_under_root(tmp_path: Path) -> None:
    source = path_source(Path("clip.mp4"), tmp_path)
    assert source.path == (tmp_path / "clip.mp4").resolve()


def test_absolute_path_under_root(tmp_path: Path) -> None:
    inside = (tmp_path / "clip.mp4").resolve()
    source = path_source(inside, tmp_path)
    assert source.path == inside


def test_path_outside_root_is_illegal(tmp_path: Path) -> None:
    outside = tmp_path.parent / "secret.mp4"
    with pytest.raises(SourceError):
        path_source(outside, tmp_path)


def test_parent_escape_is_illegal(tmp_path: Path) -> None:
    with pytest.raises(SourceError):
        path_source(Path("..") / "secret.mp4", tmp_path)


def test_https_url() -> None:
    source = url_source("https://example.com/show.mp4")
    assert isinstance(source, UrlSource)
    assert source.url == "https://example.com/show.mp4"


def test_file_url_is_illegal() -> None:
    with pytest.raises(SourceError):
        url_source("file:///C:/secret.mp4")


@pytest.mark.parametrize("raw", ["http://:8080/x", "http://user@/x", "https:///x"])
def test_a_url_without_a_host_is_illegal(raw: str) -> None:
    with pytest.raises(SourceError, match="no host"):
        url_source(raw)


def test_empty_url_is_illegal() -> None:
    with pytest.raises(SourceError):
        url_source("   ")
