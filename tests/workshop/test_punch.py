"""A 1.05 punch-in every four seconds is paint. The clocks do not move."""

from pathlib import Path

import pytest

from workshop.polish import punch_argv, punch_clip, zoompan_filter


def test_zoompan_punches_in_every_four_seconds() -> None:
    graph = zoompan_filter(1920, 1080, 30.0)
    assert graph.startswith("zoompan=")
    assert "1.05" in graph
    assert "s=1920x1080" in graph
    assert "mod(on,120)" in graph
    argv = punch_argv(Path("clip.mp4"), Path("clip.punch.mp4"), 1920, 1080, 30.0)
    assert argv[argv.index("-vf") + 1] == graph


def test_a_failed_punch_leaves_the_clip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clip = tmp_path / "clip_000.mp4"
    clip.write_bytes(b"clip")

    class _Probe:
        width = 1920
        height = 1080

        class frame_rate:
            num = 30
            den = 1

    monkeypatch.setattr("workshop.polish._probe_clip", lambda _path: _Probe())

    def boom(_argv, **_kwargs):
        class _Done:
            returncode = 1
            stderr = "zoompan failed"

        return _Done()

    monkeypatch.setattr("workshop.polish.subprocess.run", boom)
    punch_clip(clip)
    assert clip.read_bytes() == b"clip"
