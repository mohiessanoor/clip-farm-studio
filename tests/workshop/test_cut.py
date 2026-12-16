"""ffmpeg cuts on word times. A plain cut maps video and audio."""

import subprocess
from pathlib import Path

import pytest

from workshop.cut import CutError, cut_argv, cut_clips
from workshop.probe import probe_from_report, read_ffprobe
from workshop.spans import Span
from workshop.transcript import Word


def test_a_plain_cut_maps_the_first_video_and_audio() -> None:
    argv = cut_argv(Path("source.mp4"), Span(10, 70, "hello"), Path("clip.mp4"))
    assert "-filter_complex" not in argv
    assert argv[argv.index("-map") + 1] == "0:v:0"


def test_a_missing_source_is_named_before_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbid(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise AssertionError("ffmpeg must not run when the source is missing")

    monkeypatch.setattr("workshop.cut.subprocess.run", forbid)
    with pytest.raises(CutError, match="source file is missing"):
        cut_clips(tmp_path / "source.mp4", (Span(1.0, 60.0, "hello"),), tmp_path / "tray")


def test_cut_clips_rejects_empty_spans(tmp_path: Path) -> None:
    with pytest.raises(CutError, match="no clip survived"):
        cut_clips(tmp_path / "source.mp4", (), tmp_path / "tray")


def test_cut_clips_runs_ffmpeg_then_hook(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    steps: list[tuple[str, object]] = []

    def fake_ffmpeg(media: Path, span: Span, dest: Path) -> None:
        steps.append(("ffmpeg", dest.name))
        dest.write_bytes(b"mp4")

    monkeypatch.setattr("workshop.cut._run_ffmpeg", fake_ffmpeg)
    monkeypatch.setattr(
        "workshop.cut.overlay_hook", lambda dest, text: steps.append(("hook", (dest.name, text)))
    )

    clips = cut_clips(
        tmp_path / "source.mp4",
        (Span(5.0, 65.0, "hook line"),),
        tmp_path / "tray",
    )
    assert len(clips) == 1
    assert clips[0].path == tmp_path / "tray" / "clips" / "clip_000.mp4"
    assert steps == [
        ("ffmpeg", "clip_000.mp4"),
        ("hook", ("clip_000.mp4", "hook line")),
    ]


def test_cut_clips_does_not_burn_captions_or_tighten(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    steps: list[str] = []

    def fake_ffmpeg(media: Path, span: Span, dest: Path) -> None:
        steps.append("ffmpeg")
        dest.write_bytes(b"mp4")

    monkeypatch.setattr("workshop.cut._run_ffmpeg", fake_ffmpeg)
    monkeypatch.setattr("workshop.cut.overlay_hook", lambda dest, text: steps.append("hook"))

    cut_clips(
        tmp_path / "source.mp4",
        (Span(5.0, 65.0, "hook line"),),
        tmp_path / "tray",
        words=(Word(5.2, 5.6, "hello"),),
    )
    assert steps == ["ffmpeg", "hook"]
    assert not hasattr(cut_clips, "burn_centered")


def test_cut_clips_writes_a_playable_mp4_with_real_ffmpeg(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "source.mp4"
    generated = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=black:s=320x240:r=24:d=70",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo:d=70",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(source),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert generated.returncode == 0, generated.stderr

    monkeypatch.setattr("workshop.cut.overlay_hook", lambda _dest, _text: None)

    clips = cut_clips(source, (Span(2.0, 57.0, "real cut"),), tmp_path / "tray")
    assert len(clips) == 1
    assert clips[0].path.is_file()
    probed = probe_from_report(read_ffprobe(clips[0].path))
    assert probed.width == 320
    assert probed.height == 240
    assert probed.audio is not None
    assert 54.0 <= probed.duration_seconds <= 56.0
