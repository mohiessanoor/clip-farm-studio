"""A live URL becomes a finite file. The workshop never opens the stream itself."""

import subprocess
from pathlib import Path

import pytest

from workshop.acquire import acquire_url


def test_a_live_url_is_captured_for_a_bounded_time(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, list[str]] = {}

    def fake_run(args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen["args"] = list(args)
        (tmp_path / "source.mp4").write_bytes(b"clip")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_run)
    path = acquire_url("https://www.twitch.tv/tyrone", tmp_path)
    assert path.is_file()
    args = seen["args"]
    assert args[0] == "streamlink"
    duration = args[args.index("--hls-duration") + 1]
    assert duration.strip()
