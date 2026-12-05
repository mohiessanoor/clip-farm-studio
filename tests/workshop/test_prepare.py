"""Listen tiles overlap so a spoken word is not cut in half; extract writes 16 kHz mono pcm."""

import subprocess
from pathlib import Path

import pytest

from domain.probe import AudioProbe, Probe, Ratio
from workshop.extract import extract_audio, listen_clip_argv, listen_windows
from workshop.probe import LISTEN_CHUNK_SECONDS, LISTEN_OVERLAP_SECONDS, ProbeError


def _probe(audio: AudioProbe | None = AudioProbe(channels=2, sample_rate=48000, time_base=Ratio(1, 48000))) -> Probe:
    return Probe(
        width=1920,
        height=1080,
        sample_aspect_ratio="1:1",
        display_aspect_ratio="16:9",
        frame_rate=Ratio(30, 1),
        time_base=Ratio(1, 1000),
        duration_seconds=60.0,
        audio=audio,
    )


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


def test_listen_windows_exact_boundary_600_and_1192() -> None:
    assert listen_windows(600.0) == ((0.0, 600.0),)
    assert listen_windows(1192.0) == ((0.0, 600.0), (592.0, 600.0))


def test_a_listen_cut_seeks_then_limits_duration() -> None:
    argv = listen_clip_argv(Path("audio.wav"), 592.0, 30.0, Path("clip_001.flac"))
    assert argv[argv.index("-ss") + 1] == "592.000"
    assert argv[argv.index("-t") + 1] == "30.000"
    assert argv[2] == "-ss"
    assert argv.index("-ss") < argv.index("-i")


def test_extract_audio_builds_16khz_mono_pcm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    def fake_run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.extend(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr("workshop.extract.subprocess.run", fake_run)
    dest = extract_audio(tmp_path / "show.mp4", tmp_path / "tray", _probe())
    assert dest == tmp_path / "tray" / "audio.wav"
    assert seen[seen.index("-ac") + 1] == "1"
    assert seen[seen.index("-ar") + 1] == "16000"
    assert seen[seen.index("-c:a") + 1] == "pcm_s16le"


def test_extract_audio_refuses_missing_audio(tmp_path: Path) -> None:
    with pytest.raises(ProbeError, match="missing audio"):
        extract_audio(tmp_path / "silent.mp4", tmp_path / "tray", _probe(audio=None))
