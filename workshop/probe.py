"""Measure a media file into one probe label."""

import json
import math
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path


class ProbeError(Exception):
    """The file is missing a required fact, or ffprobe could not be read."""


MAX_DURATION_SECONDS = 4 * 60 * 60
LISTEN_CHUNK_SECONDS = 10 * 60
LISTEN_OVERLAP_SECONDS = 8
ALIGN_SAMPLE_RATE = 16_000
# A speech call that accepts at most 120 seconds and 8 MiB of 16-bit PCM wav.
SPEECH_CHUNK_SECONDS = 110
SPEECH_CHUNK_MAX_BYTES = 8 * 1024 * 1024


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


def aspect_ratios(video: dict, width: int, height: int) -> tuple[str, str]:
    """Square pixels when the container does not state an aspect ratio."""
    raw_sar = video.get("sample_aspect_ratio")
    if raw_sar in (None, "N/A"):
        sar = Ratio(1, 1)
    else:
        sar = parse_fraction(raw_sar, ":")
    raw_dar = video.get("display_aspect_ratio")
    if raw_dar in (None, "N/A"):
        numerator = width * sar.num
        denominator = height * sar.den
        divisor = math.gcd(numerator, denominator)
        dar = f"{numerator // divisor}:{denominator // divisor}"
    else:
        parsed = parse_fraction(raw_dar, ":")
        dar = f"{parsed.num}:{parsed.den}"
    return f"{sar.num}:{sar.den}", dar


def probe_from_report(report: dict) -> Probe:
    video = stream_of_type(report, "video")
    if video is None:
        raise ProbeError("missing video stream")
    width = require_positive_int(video.get("width"), "width")
    height = require_positive_int(video.get("height"), "height")
    sample_aspect_ratio, display_aspect_ratio = aspect_ratios(video, width, height)
    return Probe(
        width=width,
        height=height,
        sample_aspect_ratio=sample_aspect_ratio,
        display_aspect_ratio=display_aspect_ratio,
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