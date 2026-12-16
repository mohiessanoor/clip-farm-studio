"""The language probe spends under a minute before the full capture."""

import subprocess
from pathlib import Path

import pytest

from workshop.sample import SampleError, require_english_speech


def test_a_twitch_sample_uses_a_short_streamlink_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(list(args))
        if args[0] == "streamlink":
            Path(args[args.index("-o") + 1]).write_bytes(b"sample")
        elif args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.sample.subprocess.run", fake_run)
    monkeypatch.setattr("workshop.sample.spoken_language", lambda _path: "en")
    require_english_speech("https://www.twitch.tv/tyrone", tmp_path)
    assert seen[0][0] == "streamlink"
    assert seen[0][seen[0].index("--hls-duration") + 1] == "00:00:45"
    assert seen[1][0] == "ffmpeg"
    assert list(tmp_path.iterdir()) == []


def test_a_non_english_sample_is_a_sample_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workshop.align import AlignError

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if args[0] == "streamlink":
            Path(args[args.index("-o") + 1]).write_bytes(b"sample")
        elif args[0] == "ffmpeg":
            Path(args[-1]).write_bytes(b"RIFF")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.sample.subprocess.run", fake_run)

    def refuse(_path: Path) -> str:
        raise AlignError("spoken language is es")

    monkeypatch.setattr("workshop.sample.spoken_language", refuse)
    with pytest.raises(SampleError, match="spoken language is es"):
        require_english_speech("https://www.twitch.tv/tyrone", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_youtube_sample_failure_names_the_error_not_the_progress_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        assert args[0] == "yt-dlp"
        return subprocess.CompletedProcess(
            args,
            1,
            "",
            "\n".join(
                [
                    "[youtube] xJPiSrwjUKk: Downloading webpage",
                    "[youtube] xJPiSrwjUKk: Downloading visionos player API JSON",
                    "ERROR: [youtube] xJPiSrwjUKk: Sign in to confirm you’re not a bot",
                ]
            ),
        )

    monkeypatch.setattr("workshop.sample.subprocess.run", fake_run)
    with pytest.raises(SampleError, match="Sign in to confirm"):
        require_english_speech("https://www.youtube.com/watch?v=xJPiSrwjUKk", tmp_path)
