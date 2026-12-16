"""Listen tiles overlap so a spoken word is not cut in half; extract writes 16 kHz mono pcm."""

import subprocess
import wave
from pathlib import Path

import pytest

from domain.probe import AudioProbe, Probe, Ratio
from workshop.extract import (
    WAV_SHORTFALL_LIMIT_SECONDS,
    extract_audio,
    extract_listen_clips,
    listen_clip_argv,
    listen_windows,
    refuse_truncated_wav,
)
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


def test_a_tail_inside_the_overlap_stays_on_the_current_tile() -> None:
    """Ten minutes plus a hundredth is one hearing. That hundredth is grout, not a second tile."""
    assert listen_windows(600.01) == ((0.0, 600.01),)
    assert listen_windows(600.0 + LISTEN_OVERLAP_SECONDS) == ((0.0, 608.0),)


def test_a_tail_past_the_overlap_starts_the_next_tile() -> None:
    windows = listen_windows(600.0 + LISTEN_OVERLAP_SECONDS + 0.01)
    assert windows[0] == (0.0, 600.0)
    assert len(windows) == 2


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


def _silent_wav(path: Path, seconds: int) -> Path:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16_000)
        handle.writeframes(b"\x00\x00" * 16_000 * seconds)
    return path


def test_a_wav_far_shorter_than_the_probe_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The label said 1500 s. The wav is 2 s. That acquire is truncated, not a short show."""
    wav = _silent_wav(tmp_path / "audio.wav", 2)

    def no_ffmpeg(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        raise AssertionError("no tile is cut when the wav is truncated")

    monkeypatch.setattr("workshop.extract.subprocess.run", no_ffmpeg)
    with pytest.raises(ProbeError, match=r"wav is 2\.0 s but probe says 1500\.0 s"):
        extract_listen_clips(wav, tmp_path / "tray", 1500.0)
    assert not (tmp_path / "tray" / "listen").exists()


def test_a_small_probe_shortfall_still_slices_the_wav(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Probe said 32 s. Wav is 30 s. Windows follow the pcm; that gap is noise."""
    wav = _silent_wav(tmp_path / "audio.wav", 30)
    cut: list[list[str]] = []

    def fake_run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        cut.append(argv)
        Path(argv[-1]).write_bytes(b"fLaC")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr("workshop.extract.subprocess.run", fake_run)
    clips = extract_listen_clips(wav, tmp_path / "tray", 32.0)
    assert [clip.name for clip in clips] == ["clip_000.flac"]
    assert cut[0][cut[0].index("-t") + 1] == "30.000"


def test_too_large_a_shortfall_fails_the_truncation_door() -> None:
    refuse_truncated_wav(100.0, 100.0 - WAV_SHORTFALL_LIMIT_SECONDS)
    with pytest.raises(ProbeError, match="wav is"):
        refuse_truncated_wav(100.0, 100.0 - WAV_SHORTFALL_LIMIT_SECONDS - 0.1)


def test_every_tile_inside_the_audio_is_cut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    wav = _silent_wav(tmp_path / "audio.wav", 30)
    cut: list[list[str]] = []

    def fake_run(argv: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        cut.append(argv)
        Path(argv[-1]).write_bytes(b"fLaC")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr("workshop.extract.subprocess.run", fake_run)
    clips = extract_listen_clips(wav, tmp_path / "tray", 30.0)
    assert [clip.name for clip in clips] == ["clip_000.flac"]
    assert len(cut) == 1


def test_extract_audio_refuses_missing_audio(tmp_path: Path) -> None:
    with pytest.raises(ProbeError, match="missing audio"):
        extract_audio(tmp_path / "silent.mp4", tmp_path / "tray", _probe(audio=None))
