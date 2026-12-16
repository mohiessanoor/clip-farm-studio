"""yt-dlp progress lines are not the failure reason. Cookies + JS runtime attach for YouTube."""

from pathlib import Path

from workshop.ytdlp import (
    cookies_file,
    failure_detail,
    for_youtube,
    with_cookies,
    with_js_runtime,
)


def test_an_error_line_wins_over_a_progress_crumb() -> None:
    stderr = "\n".join(
        [
            "[youtube] xJPiSrwjUKk: Downloading webpage",
            "[youtube] xJPiSrwjUKk: Downloading ios player API JSON",
            "[youtube] xJPiSrwjUKk: Downloading visionos player API JSON",
            "ERROR: [youtube] xJPiSrwjUKk: Sign in to confirm you’re not a bot",
        ]
    )
    assert failure_detail(stderr, None) == (
        "ERROR: [youtube] xJPiSrwjUKk: Sign in to confirm you’re not a bot"
    )


def test_progress_only_output_falls_back_to_the_last_useful_line() -> None:
    stderr = "\n".join(
        [
            "[youtube] abc: Downloading webpage",
            "[youtube] abc: Downloading visionos player API JSON",
            "ERROR: Unable to download API page: HTTP Error 403: Forbidden",
        ]
    )
    assert "HTTP Error 403" in failure_detail(stderr, "")


def test_when_only_progress_remains_the_last_line_is_kept() -> None:
    stderr = "\n".join(
        [
            "[youtube] abc: Downloading webpage",
            "[youtube] abc: Downloading visionos player API JSON",
        ]
    )
    assert failure_detail(stderr, None) == (
        "[youtube] abc: Downloading visionos player API JSON"
    )


def test_empty_output_uses_the_fallback() -> None:
    assert failure_detail(None, None, fallback="yt-dlp failed") == "yt-dlp failed"


def test_with_cookies_inserts_the_jar_when_the_file_exists(
    tmp_path: Path, monkeypatch
) -> None:
    import config.loader as loader

    jar = tmp_path / "youtube-cookies.txt"
    jar.write_text("# Netscape\n", encoding="utf-8")
    monkeypatch.setattr(loader, "_youtube_cookies_file", loader._COOKIES_UNSET)
    monkeypatch.setenv("YOUTUBE_COOKIES_FILE", str(jar))
    assert cookies_file() == jar
    assert "YOUTUBE_COOKIES_FILE" not in __import__("os").environ
    assert with_cookies(["yt-dlp", "--no-playlist", "https://youtu.be/x"]) == [
        "yt-dlp",
        "--cookies",
        str(jar.resolve()),
        "--no-playlist",
        "https://youtu.be/x",
    ]


def test_with_cookies_is_a_no_op_without_a_jar(monkeypatch) -> None:
    import config.loader as loader

    monkeypatch.setattr(loader, "_youtube_cookies_file", loader._COOKIES_UNSET)
    monkeypatch.delenv("YOUTUBE_COOKIES_FILE", raising=False)
    monkeypatch.setenv("CLIP_FARM_CONFIG_DIR", str(Path("/missing-config-dir")))
    command = ["yt-dlp", "--no-playlist", "https://youtu.be/x"]
    assert with_cookies(command) == command


def test_with_js_runtime_names_node_when_deno_is_absent(monkeypatch) -> None:
    monkeypatch.setattr(
        "workshop.ytdlp.shutil.which",
        lambda name: r"C:\node\node.exe" if name == "node" else None,
    )
    assert with_js_runtime(["yt-dlp", "--no-playlist", "https://youtu.be/x"]) == [
        "yt-dlp",
        "--js-runtimes",
        "node",
        "--no-playlist",
        "https://youtu.be/x",
    ]


def test_for_youtube_stacks_js_runtime_then_cookies(
    tmp_path: Path, monkeypatch
) -> None:
    import config.loader as loader

    jar = tmp_path / "youtube-cookies.txt"
    jar.write_text("# Netscape\n", encoding="utf-8")
    monkeypatch.setattr(loader, "_youtube_cookies_file", loader._COOKIES_UNSET)
    monkeypatch.setenv("YOUTUBE_COOKIES_FILE", str(jar))
    monkeypatch.setattr(
        "workshop.ytdlp.shutil.which",
        lambda name: r"C:\node\node.exe" if name == "node" else None,
    )
    assert for_youtube(["yt-dlp", "-f", "ba/b", "https://youtu.be/x"]) == [
        "yt-dlp",
        "--cookies",
        str(jar.resolve()),
        "--js-runtimes",
        "node",
        "-f",
        "ba/b",
        "https://youtu.be/x",
    ]
