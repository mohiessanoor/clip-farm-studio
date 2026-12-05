"""Portion a probed file into the audio the next caller can accept."""

import subprocess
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
    """Start and length on the wav. Each next tile starts inside the previous one."""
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


def extract_listen_clips(
    wav_path: Path,
    destination_dir: Path,
    duration_seconds: float,
) -> list[Path]:
    """10-minute flac slices for Gemini, with grout. One clip when the wav is shorter."""
    windows = listen_windows(duration_seconds)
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
