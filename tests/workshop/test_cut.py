"""ffmpeg cuts on word times. A PiP layout is stacked only when one exists."""

import subprocess
from pathlib import Path

import pytest

from workshop.cut import CutError, cut_argv, cut_clips
from workshop.layout import Crop, StackLayout
from workshop.probe import probe_from_report, read_ffprobe
from workshop.spans import Span


def test_a_plain_cut_maps_the_first_video_and_audio() -> None:
    argv = cut_argv(Path("source.mp4"), Span(10, 70, "hello"), Path("clip.mp4"))
    assert "-filter_complex" not in argv
    assert argv[argv.index("-map") + 1] == "0:v:0"


def test_a_stack_layout_crops_webcam_above_gameplay() -> None:
    layout = StackLayout(
        webcam=Crop(1600, 780, 320, 300),
        gameplay=Crop(0, 0, 1600, 1080),
    )
    argv = cut_argv(Path("source.mp4"), Span(10, 70, "hello"), Path("clip.mp4"), layout)
    assert argv[argv.index("-filter_complex") + 1].startswith("[0:v]crop=")
    assert "[cam][game]vstack=inputs=2[v]" in argv[argv.index("-filter_complex") + 1]
    assert argv[argv.index("-map") + 1] == "[v]"


def test_cut_clips_rejects_empty_spans(tmp_path: Path) -> None:
    with pytest.raises(CutError, match="no clip survived"):
        cut_clips(tmp_path / "source.mp4", (), tmp_path / "tray")


def test_cut_clips_runs_ffmpeg_then_tighten_hook_and_punch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    steps: list[tuple[str, object]] = []

    def fake_ffmpeg(media: Path, span: Span, dest: Path, layout: object = None) -> None:
        steps.append(("ffmpeg", dest.name))
        dest.write_bytes(b"mp4")

    monkeypatch.setattr("workshop.cut._run_ffmpeg", fake_ffmpeg)
    monkeypatch.setattr("workshop.cut.tighten_clip", lambda dest: steps.append(("tighten", dest.name)))
    monkeypatch.setattr(
        "workshop.cut.overlay_hook", lambda dest, text: steps.append(("hook", (dest.name, text)))
    )
    monkeypatch.setattr("workshop.cut.punch_clip", lambda dest: steps.append(("punch", dest.name)))

    clips = cut_clips(
        tmp_path / "source.mp4",
        (Span(5.0, 35.0, "hook line"),),
        tmp_path / "tray",
    )
    assert len(clips) == 1
    assert clips[0].path == tmp_path / "tray" / "clips" / "clip_000.mp4"
    assert steps == [
        ("ffmpeg", "clip_000.mp4"),
        ("tighten", "clip_000.mp4"),
        ("hook", ("clip_000.mp4", "hook line")),
        ("punch", "clip_000.mp4"),
    ]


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
            "color=c=black:s=320x240:r=24:d=30",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo:d=30",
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

    monkeypatch.setattr("workshop.cut.tighten_clip", lambda _dest: None)
    monkeypatch.setattr("workshop.cut.overlay_hook", lambda _dest, _text: None)
    monkeypatch.setattr("workshop.cut.punch_clip", lambda _dest: None)

    clips = cut_clips(source, (Span(2.0, 27.0, "real cut"),), tmp_path / "tray")
    assert len(clips) == 1
    assert clips[0].path.is_file()
    probed = probe_from_report(read_ffprobe(clips[0].path))
    assert probed.width == 320
    assert probed.height == 240
    assert probed.audio is not None
    assert 24.0 <= probed.duration_seconds <= 26.0
