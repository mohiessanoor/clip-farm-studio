"""Measure a media file into one probe label."""

import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path


class ProbeError(Exception):
    """The file is missing a required fact, or ffprobe could not be read."""


MAX_DURATION_SECONDS = 4 * 60 * 60
LISTEN_CHUNK_SECONDS = 10 * 60
ALIGN_SAMPLE_RATE = 16_000


@dataclass(frozen=True)
class Ratio:
    num: int
    den: int


@dataclass(frozen=True)
class AudioProbe:
    channels: int
    sample_rate: int
    time_base: Ratio


@dataclass(frozen=True)
class Probe:
    width: int
    height: int
    sample_aspect_ratio: str
    display_aspect_ratio: str
    frame_rate: Ratio
    time_base: Ratio
    duration_seconds: float
    audio: AudioProbe | None


def parse_fraction(value: object, separator: str) -> Ratio:
    if not isinstance(value, str) or separator not in value:
        raise ProbeError(f"expected a fraction, got {value!r}")
    num_text, den_text = value.split(separator, 1)
    try:
        num = int(num_text)
        den = int(den_text)
    except ValueError as exc:
        raise ProbeError(f"expected a fraction, got {value!r}") from exc
    if den == 0:
        raise ProbeError(f"fraction has a zero denominator: {value}")
    return Ratio(num, den)


def require_text_fraction(value: object, separator: str) -> str:
    parsed = parse_fraction(value, separator)
    return f"{parsed.num}{separator}{parsed.den}"


def require_positive_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, str) and value.isdigit():
            value = int(value)
        else:
            raise ProbeError(f"missing {name}")
    if value <= 0:
        raise ProbeError(f"missing {name}")
    return value


def stream_of_type(report: dict, codec_type: str) -> dict | None:
    streams = report.get("streams")
    if not isinstance(streams, list):
        raise ProbeError("ffprobe report has no streams")
    for stream in streams:
        if isinstance(stream, dict) and stream.get("codec_type") == codec_type:
            return stream
    return None


def frame_rate_of(video: dict) -> Ratio:
    """One frame rate. r_frame_rate when it is a real fraction, otherwise avg_frame_rate."""
    for key in ("r_frame_rate", "avg_frame_rate"):
        raw = video.get(key)
        if raw in (None, "0/0"):
            continue
        try:
            return parse_fraction(raw, "/")
        except ProbeError:
            continue
    raise ProbeError("missing frame rate")


def audio_of(report: dict) -> AudioProbe | None:
    audio = stream_of_type(report, "audio")
    if audio is None:
        return None
    return AudioProbe(
        channels=require_positive_int(audio.get("channels"), "audio channels"),
        sample_rate=require_positive_int(audio.get("sample_rate"), "audio sample rate"),
        time_base=parse_fraction(audio.get("time_base"), "/"),
    )


def duration_of(report: dict) -> float:
    container = report.get("format")
    if not isinstance(container, dict):
        raise ProbeError("missing duration")
    try:
        duration = float(container["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ProbeError("missing duration") from exc
    if duration <= 0:
        raise ProbeError("missing duration")
    return duration


def probe_from_report(report: dict) -> Probe:
    video = stream_of_type(report, "video")
    if video is None:
        raise ProbeError("missing video stream")
    return Probe(
        width=require_positive_int(video.get("width"), "width"),
        height=require_positive_int(video.get("height"), "height"),
        sample_aspect_ratio=require_text_fraction(video.get("sample_aspect_ratio"), ":"),
        display_aspect_ratio=require_text_fraction(video.get("display_aspect_ratio"), ":"),
        frame_rate=frame_rate_of(video),
        time_base=parse_fraction(video.get("time_base"), "/"),
        duration_seconds=duration_of(report),
        audio=audio_of(report),
    )


def read_ffprobe(path: Path) -> dict:
    completed = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        detail = completed.stderr.strip() or "ffprobe failed"
        raise ProbeError(detail)
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ProbeError("ffprobe did not return JSON") from exc
    if not isinstance(report, dict):
        raise ProbeError("ffprobe did not return JSON")
    return report


def write_probe(media_path: Path, destination_dir: Path) -> Probe:
    probe = probe_from_report(read_ffprobe(media_path))
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination = destination_dir / "probe.json"
    destination.write_text(json.dumps(asdict(probe), indent=2) + "\n", encoding="utf-8")
    return probe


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
