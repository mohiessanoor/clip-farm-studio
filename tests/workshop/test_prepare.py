"""Listen tiles overlap so a spoken word is not cut in half."""

from pathlib import Path

from workshop.prepare import listen_clip_argv, listen_windows
from workshop.probe import LISTEN_CHUNK_SECONDS, LISTEN_OVERLAP_SECONDS


def test_a_short_show_is_one_tile() -> None:
    assert listen_windows(90.0) == ((0.0, 90.0),)


def test_the_second_tile_starts_inside_the_first() -> None:
    hop = LISTEN_CHUNK_SECONDS - LISTEN_OVERLAP_SECONDS
    windows = listen_windows(LISTEN_CHUNK_SECONDS + 30.0)
    assert windows[0] == (0.0, float(LISTEN_CHUNK_SECONDS))
    assert windows[1][0] == float(hop)
    assert windows[1][0] + windows[1][1] == LISTEN_CHUNK_SECONDS + 30.0
    overlap = windows[0][0] + windows[0][1] - windows[1][0]
    assert overlap == LISTEN_OVERLAP_SECONDS


def test_a_listen_cut_seeks_then_limits_duration() -> None:
    argv = listen_clip_argv(Path("audio.wav"), 592.0, 30.0, Path("clip_001.flac"))
    assert argv[argv.index("-ss") + 1] == "592.000"
    assert argv[argv.index("-t") + 1] == "30.000"
    assert argv[2] == "-ss"
    assert argv.index("-ss") < argv.index("-i")
