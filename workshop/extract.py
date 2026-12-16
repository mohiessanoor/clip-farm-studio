"""Portion a probed file into the audio the next caller can accept."""

import subprocess
import wave
from pathlib import Path

from config.loader import safe_subprocess_env
from workshop.probe import (
    ALIGN_SAMPLE_RATE,
    LISTEN_CHUNK_SECONDS,
    LISTEN_OVERLAP_SECONDS,
    MAX_DURATION_SECONDS,
    SPEECH_CHUNK_MAX_BYTES,
    SPEECH_CHUNK_SECONDS,
    Probe,
    ProbeError,
)

# Probe duration is a label. A small shortfall is encoder / container noise. Past
# this many seconds short of the label, the wav is a truncated acquire.
WAV_SHORTFALL_LIMIT_SECONDS = 60.0


def _run_ffmpeg(argv: list[str]) -> None:
    completed = subprocess.run(
        argv,
        check=False,
        capture_output=True,
        text=True,
        env=safe_subprocess_env(),
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "ffmpeg failed"
        raise ProbeError(detail)


def extract_audio(media_path: Path, destination_dir: Path, probe: Probe) -> Path:
    if probe.audio is None:
        raise ProbeError("missing audio")
    if probe.duration_seconds > MAX_DURATION_SECONDS:
        raise ProbeError("media longer than 4 hours")
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / "audio.wav"
    # 16 kHz mono pcm: speech mixdown. Studio wav at 4 hours does not fit Gemini or RAM.
    _run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(media_path),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(ALIGN_SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(destination),
        ]
    )
    return destination


def listen_windows(duration_seconds: float) -> tuple[tuple[float, float], ...]:
    """Start and length on the wav. Each next tile starts inside the previous one.

    A tail no longer than the overlap stays on the current tile. It is grout, not another hearing.
    """
    if duration_seconds <= 0:
        return ()
    hop = LISTEN_CHUNK_SECONDS - LISTEN_OVERLAP_SECONDS
    windows: list[tuple[float, float]] = []
    origin = 0.0
    index = 0
    while origin < duration_seconds:
        length = min(float(LISTEN_CHUNK_SECONDS), duration_seconds - origin)
        if length <= 0:
            break
        remainder = duration_seconds - (origin + length)
        if 0 < remainder <= LISTEN_OVERLAP_SECONDS:
            length = duration_seconds - origin
        windows.append((origin, length))
        if origin + length >= duration_seconds:
            break
        index += 1
        origin = index * hop
        if origin >= duration_seconds:
            break
    return tuple(windows)


def listen_clip_argv(wav_path: Path, start: float, length: float, destination: Path) -> list[str]:
    return [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-t",
        f"{length:.3f}",
        "-i",
        str(wav_path),
        "-c:a",
        "flac",
        str(destination),
    ]


def wav_seconds(wav_path: Path) -> float:
    """How long the extracted pcm actually is. The probe label may disagree."""
    with wave.open(str(wav_path), "rb") as handle:
        return handle.getnframes() / handle.getframerate()


def refuse_truncated_wav(labeled_seconds: float, audio_seconds: float) -> None:
    """Fail when the wav is far shorter than the probe said the show was."""
    shortfall = labeled_seconds - audio_seconds
    if shortfall > WAV_SHORTFALL_LIMIT_SECONDS:
        raise ProbeError(
            f"wav is {audio_seconds:.1f} s but probe says {labeled_seconds:.1f} s"
        )


def extract_listen_clips(
    wav_path: Path,
    destination_dir: Path,
    duration_seconds: float,
) -> list[Path]:
    """10-minute flac slices for Gemini, with grout. One clip when the wav is shorter.

    Windows follow the wav that was written, not the probe label. A large shortfall
    against the label is a truncated acquire and fails before any tile is cut.
    """
    audio_seconds = wav_seconds(wav_path)
    refuse_truncated_wav(duration_seconds, audio_seconds)
    windows = listen_windows(audio_seconds)
    if not windows:
        raise ProbeError("listen clips missing")
    listen_dir = destination_dir / "listen"
    listen_dir.mkdir(parents=True, exist_ok=True)
    clips: list[Path] = []
    for index, (start, length) in enumerate(windows):
        destination = listen_dir / f"clip_{index:03d}.flac"
        _run_ffmpeg(listen_clip_argv(wav_path, start, length, destination))
        clips.append(destination)
    return clips


def extract_wav_chunks(clip_path: Path, destination_dir: Path) -> list[Path]:
    """16 kHz mono wav slices for a speech call with a two-minute limit."""
    destination_dir.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(clip_path),
            "-f",
            "segment",
            "-segment_time",
            str(SPEECH_CHUNK_SECONDS),
            "-reset_timestamps",
            "1",
            "-ac",
            "1",
            "-ar",
            str(ALIGN_SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            str(destination_dir / "chunk_%03d.wav"),
        ]
    )
    chunks = sorted(destination_dir.glob("chunk_*.wav"))
    if not chunks:
        raise ProbeError("speech chunks missing")
    for chunk in chunks:
        if chunk.stat().st_size > SPEECH_CHUNK_MAX_BYTES:
            raise ProbeError("speech chunk is too large")
    return chunks
