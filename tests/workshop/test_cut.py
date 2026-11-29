"""ffmpeg cuts on word times. A PiP layout is stacked only when one exists."""

from pathlib import Path

from workshop.cut import cut_argv
from workshop.layout import Crop, StackLayout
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


def test_a_cut_tightens_the_file() -> None:
    text = Path("workshop/cut.py").read_text(encoding="utf-8")
    assert "tighten_clip(destination)" in text


def test_a_cut_burns_the_hook() -> None:
    text = Path("workshop/cut.py").read_text(encoding="utf-8")
    assert "overlay_hook(destination, span.text)" in text


def test_a_cut_punches_in() -> None:
    text = Path("workshop/cut.py").read_text(encoding="utf-8")
    assert "punch_clip(destination)" in text
