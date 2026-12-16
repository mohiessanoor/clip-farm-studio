"""Vision events keep the YOLO clock. A time in the Qwen reply is discarded."""

from pathlib import Path

import pytest

from aigateway import GatewayError, GatewayReply
from config.credentials import VisionCredentials
from domain.signal import SignalKind
from workshop.yolo import YoloError
from workshop.vision import (
    VISION_MODEL,
    VisionError,
    vision_detections,
    vision_events,
    vision_from_media,
    vision_request,
    vision_signals,
)


def test_a_detection_uses_the_yolo_time() -> None:
    signals = vision_signals(
        "job-vision-1",
        {"detections": [{"time": 70.0, "score": 0.9}]},
        {
            "events": [
                {
                    "text": "goal",
                    "time": 12.0,
                    "start": 1.0,
                    "end": 99.0,
                    "bbox": [0, 0, 10, 10],
                }
            ]
        },
    )
    assert len(signals) == 1
    assert signals[0].job_id == "job-vision-1"
    assert signals[0].kind is SignalKind.VISION
    assert signals[0].start == 70.0
    assert signals[0].end == 70.5
    assert signals[0].score == 1.0
    assert signals[0].metadata["label"] == "goal"
    assert "bbox" not in signals[0].metadata
    assert signals[0].metadata.get("time") is None


def test_a_stated_qwen_score_is_kept() -> None:
    signals = vision_signals(
        "job-vision-1",
        {"detections": [{"time": 12.5}]},
        {"events": [{"text": "face", "score": 0.4, "time": 99.0}]},
    )
    assert signals[0].start == 12.5
    assert signals[0].end == 13.0
    assert signals[0].score == 0.4
    assert signals[0].metadata["label"] == "face"


def test_a_detection_without_a_name_still_marks_the_clock() -> None:
    signals = vision_signals(
        "job-vision-1",
        {"detections": [{"time": 8.0}]},
        {"events": []},
    )
    assert len(signals) == 1
    assert signals[0].start == 8.0
    assert signals[0].end == 8.5
    assert signals[0].score == 1.0
    assert signals[0].metadata == {}


def test_an_event_without_a_detection_is_dropped() -> None:
    signals = vision_signals(
        "job-vision-1",
        {"detections": []},
        {"events": [{"text": "goal", "time": 70.0}]},
    )
    assert signals == ()


def test_a_payload_that_is_not_events_is_refused() -> None:
    with pytest.raises(VisionError, match="vision payload is not events"):
        vision_signals(
            "job-vision-1",
            {"detections": [{"time": 1.0}]},
            {"peaks": []},
        )


def test_detections_that_are_not_detections_are_refused() -> None:
    with pytest.raises(VisionError, match="vision detections are not detections"):
        vision_signals("job-vision-1", {"events": []}, {"events": []})


def test_sampling_is_two_frames_per_second(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    seen: list[float] = []

    def fake_hit(_media: Path, moment: float) -> bytes | None:
        seen.append(moment)
        return b"jpeg" if moment == 0.5 else None

    monkeypatch.setattr("workshop.vision._detection_frame", fake_hit)
    payload = vision_detections(media, 1.5)
    assert seen == [0.0, 0.5, 1.0]
    assert payload == {"detections": [{"time": 0.5}]}


def test_a_yolo_clock_on_the_frame_is_discarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")

    monkeypatch.setattr("workshop.vision._detection_frame", lambda _m, _t: b"jpeg")
    payload = vision_detections(media, 0.6)
    assert payload == {"detections": [{"time": 0.0}, {"time": 0.5}]}


def test_a_sample_with_no_picture_keeps_the_hits_around_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The instant past the last picture is a miss. It does not discard the scan."""
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")

    def fake_hit(_media: Path, moment: float) -> bytes | None:
        if moment == 0.5:
            raise YoloError(
                "Nothing was written into output file, because at least one of its streams received no packets.\nConversion failed!"
            )
        return b"jpeg"

    monkeypatch.setattr("workshop.vision._detection_frame", fake_hit)
    payload = vision_detections(media, 1.5)
    assert payload == {"detections": [{"time": 0.0}, {"time": 1.0}]}


def test_a_broken_grab_still_refuses_the_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")

    def fake_hit(_media: Path, moment: float) -> bytes | None:
        if moment == 0.5:
            raise YoloError("ffmpeg failed")
        return b"jpeg"

    monkeypatch.setattr("workshop.vision._detection_frame", fake_hit)
    with pytest.raises(VisionError, match="ffmpeg failed"):
        vision_detections(media, 1.5)


def test_no_hits_are_an_empty_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr("workshop.vision._detection_frame", lambda _m, _t: None)
    assert vision_detections(media, 1.0) == {"detections": []}


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(VisionError, match="not a file"):
        vision_detections(tmp_path / "missing.mp4", 1.0)


def test_the_instruction_comes_before_the_frame() -> None:
    request = vision_request(0, b"jpeg-bytes")
    assert request["body"]["model"] == "qwen/qwen3-vl-8b-instruct"
    messages = request["body"]["messages"]
    assert messages[0]["role"] == "system"
    assert "timestamps" in messages[0]["content"].lower()
    assert messages[1]["role"] == "user"
    assert messages[1]["content"][0]["type"] == "image_url"
    assert "data:image/jpeg;base64," in messages[1]["content"][0]["image_url"]["url"]


def test_the_preferred_model_is_qwen3_vl() -> None:
    assert VISION_MODEL == "qwen/qwen3-vl-8b-instruct"


def test_empty_frames_emit_no_events(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "workshop.openrouter.exchange",
        lambda *_args, **_kwargs: pytest.fail("empty frames must not call Qwen"),
    )
    assert vision_events((), VisionCredentials(openrouter_api_key="test-key")) == {"events": []}


def test_a_qwen_clock_is_discarded(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_exchange(
        route: str,
        model: str,
        payload: dict[str, object],
        creds: object,
    ) -> GatewayReply:
        seen["route"] = route
        seen["model"] = model
        seen["payload"] = payload
        seen["creds"] = creds
        content = '{"text": "goal", "time": 99, "start": 1, "end": 8}'
        return GatewayReply(
            status=200,
            text=content,
            body={"choices": [{"message": {"content": content}}]},
        )

    monkeypatch.setattr("workshop.openrouter.exchange", fake_exchange)
    payload = vision_events((b"frame-bytes",), VisionCredentials(openrouter_api_key="test-key"))
    assert seen["route"] == "openrouter"
    assert seen["model"] == VISION_MODEL
    sent = seen["payload"]
    assert isinstance(sent, dict)
    messages = sent["messages"]
    assert isinstance(messages, list)
    assert messages[0]["role"] == "system"
    assert "Do not include timestamps" in messages[0]["content"]
    assert messages[1]["content"][0]["type"] == "image_url"
    assert payload == {"events": [{"text": "goal", "score": 1.0}]}
    signals = vision_signals(
        "job-vision-1",
        {"detections": [{"time": 70.0}]},
        payload,
    )
    assert signals[0].start == 70.0
    assert signals[0].metadata["label"] == "goal"


def test_a_missing_qwen_key_is_refused() -> None:
    with pytest.raises(ValueError, match="VisionCredentials requires openrouter_api_key"):
        VisionCredentials(openrouter_api_key="")


def test_vision_from_media_names_hits_in_clock_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): (
            {"detections": [{"time": 70.0}, {"time": 90.0}]},
            (b"jpeg-70", b"jpeg-90"),
        ),
    )
    replies = iter(['{"text": "goal"}', '{"text": "save"}'])

    def fake_exchange(*_args: object, **_kwargs: object) -> GatewayReply:
        content = next(replies)
        return GatewayReply(
            status=200,
            text=content,
            body={"choices": [{"message": {"content": content}}]},
        )

    monkeypatch.setattr("workshop.openrouter.exchange", fake_exchange)
    signals = vision_from_media(
        "job-vision-1",
        media,
        12.5,
        VisionCredentials(openrouter_api_key="test-key"),
        windows=((0.0, 12.5),),
    )
    assert [s.start for s in signals] == [70.0, 90.0]
    assert [s.metadata["label"] for s in signals] == ["goal", "save"]


def test_a_bad_name_does_not_blank_the_other_frames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): (
            {"detections": [{"time": 70.0}, {"time": 90.0}]},
            (b"jpeg-70", b"jpeg-90"),
        ),
    )
    replies = iter(["not-json", '{"text": "save"}'])

    def fake_exchange(*_args: object, **_kwargs: object) -> GatewayReply:
        content = next(replies)
        return GatewayReply(
            status=200,
            text=content,
            body={"choices": [{"message": {"content": content}}]},
        )

    monkeypatch.setattr("workshop.openrouter.exchange", fake_exchange)
    signals = vision_from_media(
        "job-vision-1",
        media,
        12.5,
        VisionCredentials(openrouter_api_key="test-key"),
        windows=((0.0, 12.5),),
    )
    assert [s.start for s in signals] == [70.0, 90.0]
    assert signals[0].metadata == {}
    assert signals[1].metadata["label"] == "save"


def test_vision_from_media_keeps_clocks_when_qwen_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): ({"detections": [{"time": 70.0}]}, (b"jpeg",)),
    )

    def qwen_down(*_args: object, **_kwargs: object) -> GatewayReply:
        raise GatewayError("request failed: 503", status=503)

    monkeypatch.setattr("workshop.openrouter.exchange", qwen_down)
    signals = vision_from_media(
        "job-vision-1",
        media,
        12.5,
        VisionCredentials(openrouter_api_key="test-key"),
        windows=((0.0, 12.5),),
    )
    assert len(signals) == 1
    assert signals[0].kind is SignalKind.VISION
    assert signals[0].start == 70.0
    assert signals[0].end == 70.5
    assert signals[0].metadata == {}


def test_hits_closer_than_fifteen_seconds_are_not_each_posted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    times = [index * 0.5 for index in range(41)]
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): (
            {"detections": [{"time": moment} for moment in times]},
            tuple(b"jpeg" for _ in times),
        ),
    )
    posts = 0

    class _Reply:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"choices": [{"message": {"content": '{"text": "named"}'}}]}

    def fake_request(_method: str, _url: str, **_kwargs: object) -> _Reply:
        nonlocal posts
        posts += 1
        return _Reply()

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    signals = vision_from_media(
        "job-vision-1",
        media,
        20.0,
        VisionCredentials(openrouter_api_key="test-key"),
        windows=((0.0, 20.0),),
    )
    assert posts == 2
    assert [signal.start for signal in signals] == times
    named = [signal.start for signal in signals if signal.metadata.get("label") == "named"]
    assert named == [0.0, 15.0]
    assert signals[1].start == 0.5
    assert signals[1].metadata == {}


def test_qwen_posts_are_capped_at_forty_and_spread_across_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    count = 60
    step = 15.0
    times = [index * step for index in range(count)]
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): (
            {"detections": [{"time": moment} for moment in times]},
            tuple(b"jpeg" for _ in times),
        ),
    )
    posts = 0

    class _Reply:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"choices": [{"message": {"content": '{"text": "named"}'}}]}

    def fake_request(_method: str, _url: str, **_kwargs: object) -> _Reply:
        nonlocal posts
        posts += 1
        return _Reply()

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    signals = vision_from_media(
        "job-vision-1",
        media,
        times[-1] + 1,
        VisionCredentials(openrouter_api_key="test-key"),
        windows=((0.0, times[-1] + 1),),
    )
    assert posts == 40
    assert len(signals) == count
    named = [signal.start for signal in signals if signal.metadata.get("label") == "named"]
    assert len(named) == 40
    assert named[0] == 0.0
    assert named[-1] == times[-1]
    assert all(later - earlier >= 15.0 for earlier, later in zip(named, named[1:]))
    assert any(signal.metadata == {} for signal in signals)


def test_vision_events_refuses_more_than_forty_frames(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "aigateway.routes.httpx.request",
        lambda *_a, **_k: pytest.fail("over-cap frames must not POST"),
    )
    with pytest.raises(VisionError, match="at most 40"):
        vision_events(tuple(b"jpeg" for _ in range(41)), VisionCredentials(openrouter_api_key="k"))


def test_qwen_spread_uses_clock_time_not_hit_index(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    # 45 hits clustered in the first 12 minutes, plus two sparse hits hours later.
    times = [index * 15.0 for index in range(45)] + [3600.0, 7200.0]
    monkeypatch.setattr(
        "workshop.vision._scan",
        lambda _media, _duration, _windows=(): (
            {"detections": [{"time": moment} for moment in times]},
            tuple(b"jpeg" for _ in times),
        ),
    )

    class _Reply:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"choices": [{"message": {"content": '{"text": "named"}'}}]}

    monkeypatch.setattr("aigateway.routes.httpx.request", lambda *_a, **_k: _Reply())
    signals = vision_from_media(
        "job-vision-1",
        media,
        7210.0,
        VisionCredentials(openrouter_api_key="test-key"),
        windows=((0.0, 7210.0),),
    )
    named = [signal.start for signal in signals if signal.metadata.get("label") == "named"]
    assert len(named) == 40
    assert 0.0 in named
    assert 3600.0 in named
    assert 7200.0 in named


def test_a_qwen_score_above_one_is_clamped() -> None:
    signals = vision_signals(
        "job-vision-1",
        {"detections": [{"time": 12.5}]},
        {"events": [{"text": "face", "score": 2.0}]},
    )
    assert signals[0].score == 1.0


def test_empty_windows_skip_vision(tmp_path: Path) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    assert vision_from_media("job-vision-1", media, 12.5, windows=()) == ()
