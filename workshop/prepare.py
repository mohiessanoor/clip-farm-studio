"""Portion a probed file into the audio the next caller can accept."""

import subprocess
from pathlib import Path

from workshop.probe import (
    ALIGN_SAMPLE_RATE,
    LISTEN_CHUNK_SECONDS,
    MAX_DURATION_SECONDS,
    SPEECH_CHUNK_MAX_BYTES,
    SPEECH_CHUNK_SECONDS,
    Probe,
    ProbeError,
)


def _run_ffmpeg(argv: list[str]) -> None:
    completed = subprocess.run(argv, check=False, capture_output=True, text=True)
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


def extract_listen_clips(wav_path: Path, destination_dir: Path) -> list[Path]:
    """10-minute flac slices for Gemini. One clip when the wav is shorter."""
    listen_dir = destination_dir / "listen"
    listen_dir.mkdir(parents=True, exist_ok=True)
    _run_ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(wav_path),
            "-f",
            "segment",
            "-segment_time",
            str(LISTEN_CHUNK_SECONDS),
            "-reset_timestamps",
            "1",
            "-c:a",
            "flac",
            str(listen_dir / "clip_%03d.flac"),
        ]
    )
    clips = sorted(listen_dir.glob("clip_*.flac"))
    if not clips:
        raise ProbeError("listen clips missing")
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
