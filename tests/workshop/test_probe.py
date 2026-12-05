"""Probe refuses missing facts and durations over 4 hours; missing aspect ratio means square pixels."""

from pathlib import Path
from typing import Any

import pytest

from workshop.probe import MAX_DURATION_SECONDS, ProbeError, probe_from_report, write_probe


def _valid_report(**overrides: Any) -> dict[str, Any]:
    video: dict[str, Any] = {
        "codec_type": "video",
        "width": 1920,
        "height": 1080,
        "r_frame_rate": "24000/1001",
        "time_base": "1/1000",
    }
    report: dict[str, Any] = {
        "streams": [video],
        "format": {"duration": "60.0"},
    }
    report.update(overrides)
    return report


def test_a_picture_without_an_aspect_ratio_is_square() -> None:
    probe = probe_from_report(_valid_report())
    assert probe.sample_aspect_ratio == "1:1"
    assert probe.display_aspect_ratio == "16:9"


def test_probe_refuses_missing_video_stream() -> None:
    report = _valid_report(streams=[{"codec_type": "audio", "channels": 2, "sample_rate": "48000", "time_base": "1/48000"}])
    with pytest.raises(ProbeError, match="missing video stream"):
        probe_from_report(report)


@pytest.mark.parametrize("field", ["width", "height", "r_frame_rate"])
def test_probe_refuses_missing_video_fact(field: str) -> None:
    report = _valid_report()
    del report["streams"][0][field]
    with pytest.raises(ProbeError):
        probe_from_report(report)


def test_probe_refuses_missing_duration() -> None:
    report = _valid_report(format={})
    with pytest.raises(ProbeError, match="missing duration"):
        probe_from_report(report)


def test_probe_accepts_exactly_four_hours() -> None:
    probe = probe_from_report(_valid_report(format={"duration": str(MAX_DURATION_SECONDS)}))
    assert probe.duration_seconds == float(MAX_DURATION_SECONDS)


def test_probe_refuses_duration_over_four_hours() -> None:
    report = _valid_report(format={"duration": str(MAX_DURATION_SECONDS + 1)})
    with pytest.raises(ProbeError, match="4 hours"):
        probe_from_report(report)


def test_write_probe_refuses_over_four_hours_before_writing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    over = _valid_report(format={"duration": str(MAX_DURATION_SECONDS + 1)})
    monkeypatch.setattr("workshop.probe.read_ffprobe", lambda _path: over)
    with pytest.raises(ProbeError, match="4 hours"):
        write_probe(tmp_path / "long.mp4", tmp_path / "tray")
    assert not (tmp_path / "tray" / "probe.json").exists()
