"""Stage 4.5, proof 1: the Qwen POST gate, measured at the wire.

Existing vision tests count lines at `workshop.vision._run_openrouter`. These count the
requests that would leave the machine, so a second POST per line, a retry, or a gate that
only thins the JSONL would still be caught.
"""

import base64
from pathlib import Path

import pytest

from config.credentials import VisionCredentials
from domain.signal import SignalKind
from workshop.vision import vision_detections, vision_from_media

_CREDS = VisionCredentials(openrouter_api_key="test-key")
_STEP = 0.5


class _Reply:
    def __init__(self, status_code: int = 200, text: str = "named") -> None:
        self.status_code = status_code
        self._text = text

    def json(self) -> dict[str, object]:
        content = '{"text": "%s"}' % self._text
        return {"choices": [{"message": {"content": content}}]}


def _frame_for(moment: float) -> bytes:
    return f"frame@{moment}".encode("ascii")


def _clock_of(kwargs: dict[str, object]) -> float:
    """Frames carry their YOLO clock in their bytes, so a POST can be traced to a hit."""
    body = kwargs["json"]
    assert isinstance(body, dict)
    url = body["messages"][1]["content"][0]["image_url"]["url"]
    raw = base64.b64decode(url.split(",", 1)[1]).decode("ascii")
    return float(raw.removeprefix("frame@"))


def _scan_every_half_second(monkeypatch: pytest.MonkeyPatch, duration: float) -> list[float]:
    count = int(duration / _STEP)
    times = [index * _STEP for index in range(count)]
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): (
            {"detections": [{"time": moment} for moment in times]},
            tuple(_frame_for(moment) for moment in times),
        ),
    )
    return times


def test_a_four_hour_log_posts_at_most_forty_times_fifteen_seconds_apart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    duration = 4 * 60 * 60.0
    times = _scan_every_half_second(monkeypatch, duration)
    posted: list[float] = []

    def fake_request(_method: str, _url: str, **kwargs: object) -> _Reply:
        posted.append(_clock_of(kwargs))
        return _Reply()

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    signals = vision_from_media(
        "job-gate", media, duration, _CREDS, windows=((0.0, duration),)
    )

    assert 0 < len(posted) <= 40
    assert all(later - earlier >= 15.0 for earlier, later in zip(posted, posted[1:]))
    # Spread, not the first forty minutes of the stream.
    assert posted[0] <= 15.0
    assert posted[-1] >= duration * 0.95
    ideal_gap = duration / 39
    assert max(later - earlier for earlier, later in zip(posted, posted[1:])) <= 2 * ideal_gap
    # Every YOLO hit still exists with its own clock. Only the posted ones are named.
    assert [signal.start for signal in signals] == times
    assert all(signal.kind is SignalKind.VISION for signal in signals)
    named = {signal.start for signal in signals if signal.metadata.get("label") == "named"}
    assert named == set(posted)
    assert all(
        signal.metadata == {} for signal in signals if signal.start not in named
    )


def test_a_failed_post_is_not_retried_and_does_not_spend_the_cap_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    times = [0.0, 20.0, 40.0]
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): (
            {"detections": [{"time": moment} for moment in times]},
            tuple(_frame_for(moment) for moment in times),
        ),
    )
    posted: list[float] = []

    def fake_request(_method: str, _url: str, **kwargs: object) -> _Reply:
        moment = _clock_of(kwargs)
        posted.append(moment)
        return _Reply(status_code=429) if moment == 20.0 else _Reply()

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    signals = vision_from_media(
        "job-gate", media, 60.0, _CREDS, windows=((0.0, 60.0),)
    )

    assert posted == [0.0, 20.0, 40.0]
    assert [signal.start for signal in signals] == times
    assert [signal.metadata.get("label", "") for signal in signals] == ["named", "", "named"]


def test_without_a_qwen_credential_nothing_is_posted_and_every_clock_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    times = _scan_every_half_second(monkeypatch, 120.0)
    monkeypatch.setattr(
        "aigateway.routes.httpx.request",
        lambda *_a, **_k: pytest.fail("no credential means no POST"),
    )
    signals = vision_from_media("job-gate", media, 120.0, None, windows=((0.0, 120.0),))

    assert [signal.start for signal in signals] == times
    assert all(signal.metadata == {} for signal in signals)


def test_a_log_that_needs_no_thinning_posts_every_hit_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    times = [0.0, 15.0, 30.0, 45.0, 60.0]
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): (
            {"detections": [{"time": moment} for moment in times]},
            tuple(_frame_for(moment) for moment in times),
        ),
    )
    posted: list[float] = []

    def fake_request(_method: str, _url: str, **kwargs: object) -> _Reply:
        posted.append(_clock_of(kwargs))
        return _Reply()

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    signals = vision_from_media(
        "job-gate", media, 90.0, _CREDS, windows=((0.0, 90.0),)
    )

    assert posted == times
    assert all(signal.metadata.get("label") == "named" for signal in signals)


def test_the_yolo_scan_has_no_frame_cap_inside_a_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The gate thins the billed names. It must not thin the 2 FPS sampler inside a window."""
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    sampled: list[float] = []

    def every_frame_hits(_media: Path, moment: float) -> bytes:
        sampled.append(moment)
        return b"jpeg"

    monkeypatch.setattr("workshop.vision._detection_frame", every_frame_hits)
    payload = vision_detections(media, 600.0, windows=((0.0, 600.0),))

    assert len(sampled) == 1200
    assert sampled[:3] == [0.0, 0.5, 1.0]
    detections = payload["detections"]
    assert isinstance(detections, list)
    assert len(detections) == 1200
