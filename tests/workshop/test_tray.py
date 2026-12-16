"""The tray folder names the stream, then the job id."""

from pathlib import Path

from domain.source import PathSource, UrlSource
from workshop.tray import label_from_source, label_from_url, render_tray, stream_slug


def test_stream_slug_keeps_letters_and_digits() -> None:
    assert stream_slug("Yogscast") == "yogscast"
    assert stream_slug("PRINCE PLAYS!") == "prince_plays"
    assert stream_slug("  ") == ""


def test_label_from_twitch_and_kick_urls() -> None:
    assert label_from_url("https://www.twitch.tv/loeya") == "loeya"
    assert label_from_url("https://www.twitch.tv/videos/999") == "999"
    assert label_from_url("https://kick.com/TeiganFoxxe") == "TeiganFoxxe"


def test_label_from_youtube_uses_the_video_id() -> None:
    assert label_from_url("https://www.youtube.com/watch?v=faBfmpsLu8c") == "faBfmpsLu8c"


def test_label_from_source_uses_path_stem() -> None:
    assert label_from_source(PathSource(path=Path("C:/media/ohnepixel.mp4"))) == "ohnepixel"
    assert label_from_source(UrlSource(url="https://www.twitch.tv/yogscast")) == "yogscast"


def test_render_tray_puts_the_stream_before_the_job_id() -> None:
    tray = render_tray("abc123", "Yogscast")
    assert tray.name == "render_yogscast_abc123"
    assert tray.parent.name == "out"


def test_render_tray_without_a_stream_keeps_the_old_shape() -> None:
    assert render_tray("abc123", None).name == "render_abc123"
    assert render_tray("abc123", "   ").name == "render_abc123"
