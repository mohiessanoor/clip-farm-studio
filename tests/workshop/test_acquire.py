"""A live URL becomes a finite file. The workshop never opens the stream itself."""

import subprocess
from pathlib import Path

import pytest

from workshop.acquire import AcquireError, acquire_url


@pytest.fixture(autouse=True)
def english_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("workshop.acquire.require_english_speech", lambda *_args, **_kwargs: None)


def _fake_live_tools(
    tmp_path: Path, seen: list[list[str]], *, ffmpeg_code: int = 0
) -> object:
    """streamlink writes where -o says. ffmpeg writes its last argument."""

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        if args[0] == "streamlink" and "--stream-url" in args:
            return subprocess.CompletedProcess(args, 0, "https://example.test/live.m3u8", "")
        if args[0] == "streamlink":
            Path(args[args.index("-o") + 1]).write_bytes(b"raw capture")
        elif args[0] == "ffmpeg" and ffmpeg_code == 0:
            Path(args[-1]).write_bytes(b"rebased capture")
        return subprocess.CompletedProcess(
            args, ffmpeg_code if args[0] == "ffmpeg" else 0, "", "rebase failed" if ffmpeg_code else ""
        )

    return fake_run


def test_a_live_url_is_captured_for_a_bounded_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr("workshop.acquire.subprocess.run", _fake_live_tools(tmp_path, seen))
    path = acquire_url("https://www.twitch.tv/tyrone", tmp_path)
    assert path.is_file()
    check, capture = seen[0], seen[1]
    assert check[0] == "streamlink"
    assert "--stream-url" in check
    assert "--hls-duration" not in check
    assert capture[0] == "streamlink"
    duration = capture[capture.index("--hls-duration") + 1]
    assert duration == "01:00:00"


def test_a_live_capture_is_rebased_to_zero_before_anything_measures_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Twitch stamps a capture with the broadcast's clock. The probe would read 3h16m for one hour."""
    seen: list[list[str]] = []
    monkeypatch.setattr("workshop.acquire.subprocess.run", _fake_live_tools(tmp_path, seen))
    path = acquire_url("https://www.twitch.tv/tyrone", tmp_path)

    assert [command[0] for command in seen] == ["streamlink", "streamlink", "ffmpeg"]
    rebase = seen[2]
    assert rebase[rebase.index("-c") + 1] == "copy"
    assert "-copyts" not in rebase
    raw = Path(seen[1][seen[1].index("-o") + 1])
    assert rebase[rebase.index("-i") + 1] == str(raw)
    assert path == tmp_path / "source.mp4"
    assert path.read_bytes() == b"rebased capture"
    assert not raw.exists()
    assert [item.name for item in tmp_path.iterdir()] == ["source.mp4"]


def test_a_streamlink_reason_on_stdout_is_the_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        return subprocess.CompletedProcess(
            args,
            1,
            "error: No playable streams found on this URL: https://www.twitch.tv/kaicenat",
            "",
        )

    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    with pytest.raises(AcquireError, match="No playable streams found"):
        acquire_url("https://www.twitch.tv/kaicenat", tmp_path)
    assert len(seen) == 1
    assert "--hls-duration" not in seen[0]
    assert list(tmp_path.iterdir()) == []


def test_a_live_check_without_a_playable_url_does_not_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    with pytest.raises(AcquireError, match="no live stream to capture"):
        acquire_url("https://www.twitch.tv/tyrone", tmp_path)
    assert len(seen) == 1
    assert "--stream-url" in seen[0]


def test_a_failed_rebase_is_an_acquire_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []
    monkeypatch.setattr("workshop.acquire.subprocess.run", _fake_live_tools(tmp_path, seen, ffmpeg_code=1))
    with pytest.raises(AcquireError, match="rebase failed"):
        acquire_url("https://www.twitch.tv/tyrone", tmp_path)


def test_a_finished_video_is_cut_to_one_hour_thirty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        (tmp_path / "source.mp4").write_bytes(b"vod")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    acquire_url("https://www.twitch.tv/videos/123", tmp_path)
    assert [command[0] for command in seen] == ["yt-dlp"]
    assert seen[0][seen[0].index("--download-sections") + 1] == "*0-5400"


def test_a_kick_channel_is_captured_for_one_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Kick channel URLs used to take the VOD 90-minute path and burn the RQ fuse."""
    seen: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        (tmp_path / "source.mp4").write_bytes(b"kick live")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    path = acquire_url("https://kick.com/paymoneywubby", tmp_path)
    assert path == tmp_path / "source.mp4"
    assert [command[0] for command in seen] == ["yt-dlp"]
    assert "--download-sections" not in seen[0]
    assert seen[0][seen[0].index("--downloader-args") + 1] == "ffmpeg_o:-t 3600"
    assert "--cookies" not in seen[0]


def test_a_kick_vod_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "workshop.acquire.subprocess.run",
        lambda *_a, **_k: pytest.fail("Kick VODs must not download"),
    )
    with pytest.raises(AcquireError, match="Kick VODs are not acquired"):
        acquire_url("https://kick.com/paymoneywubby/videos/123", tmp_path)


def test_youtube_vod_gets_for_youtube_and_twitch_vod_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        (tmp_path / "source.mp4").write_bytes(b"vod")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(
        "workshop.acquire.ytdlp_for_youtube",
        lambda command: ["yt-dlp", "--cookies", "jar.txt", *command[1:]],
    )
    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    acquire_url("https://www.youtube.com/watch?v=abc123", tmp_path)
    assert "--cookies" in seen[0]
    seen.clear()
    (tmp_path / "source.mp4").unlink()
    acquire_url("https://www.twitch.tv/videos/123", tmp_path)
    assert "--cookies" not in seen[0]


def test_an_existing_source_skips_sample_and_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    existing = tmp_path / "source.mp4"
    existing.write_bytes(b"already acquired")
    seen: list[list[str]] = []

    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("sample must not run when source exists")

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.acquire.require_english_speech", boom)
    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    path = acquire_url("https://kick.com/paymoneywubby", tmp_path)
    assert path == existing
    assert path.read_bytes() == b"already acquired"
    assert seen == []


def test_a_partial_source_does_not_skip_acquire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "source.mp4.part").write_bytes(b"still downloading")
    seen: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        (tmp_path / "source.mp4").write_bytes(b"finished")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    path = acquire_url("https://kick.com/paymoneywubby", tmp_path)
    assert path.read_bytes() == b"finished"
    assert seen


def test_a_missing_binary_raises_acquire_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing_binary(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError("No such file or directory: 'yt-dlp'")

    monkeypatch.setattr("workshop.acquire.subprocess.run", missing_binary)
    with pytest.raises(AcquireError, match="yt-dlp is not installed"):
        acquire_url("https://www.youtube.com/watch?v=abc123", tmp_path)


def test_a_non_english_sample_fails_before_the_hour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workshop.sample import SampleError

    seen: list[list[str]] = []

    def boom(*_args: object, **_kwargs: object) -> None:
        raise SampleError("spoken language is es")

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.acquire.require_english_speech", boom)
    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    with pytest.raises(AcquireError, match="spoken language is es"):
        acquire_url("https://www.twitch.tv/tyrone", tmp_path)
    assert seen == []
