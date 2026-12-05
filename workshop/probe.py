"""Measure a media file into one probe label."""

import json
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any

from config.loader import safe_subprocess_env
from domain.probe import MAX_DURATION_SECONDS, Probe, ProbeError, probe_from_report

__all__ = [
    "ALIGN_SAMPLE_RATE",
    "LISTEN_CHUNK_SECONDS",
    "LISTEN_OVERLAP_SECONDS",
    "MAX_DURATION_SECONDS",
    "Probe",
    "ProbeError",
    "SPEECH_CHUNK_MAX_BYTES",
    "SPEECH_CHUNK_SECONDS",
    "probe_from_report",
    "read_ffprobe",
    "write_probe",
]

LISTEN_CHUNK_SECONDS = 10 * 60
LISTEN_OVERLAP_SECONDS = 8
ALIGN_SAMPLE_RATE = 16_000
# A speech call that accepts at most 120 seconds and 8 MiB of 16-bit PCM wav.
SPEECH_CHUNK_SECONDS = 110
SPEECH_CHUNK_MAX_BYTES = 8 * 1024 * 1024


def read_ffprobe(path: Path) -> dict[str, Any]:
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
        env=safe_subprocess_env(),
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