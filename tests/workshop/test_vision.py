"""Vision events keep the YOLO clock. A time in the Qwen reply is discarded."""

from pathlib import Path

import pytest

from domain.signal import SignalKind
from workshop import yolo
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

    def fake_hit(_media: Path, moment: float) -> bool:
        seen.append(moment)
        return moment == 0.5

    monkeypatch.setattr("workshop.vision._frame_has_detection", fake_hit)
    payload = vision_detections(media, 1.5)
    assert seen == [0.0, 0.5, 1.0]
    assert payload == {"detections": [{"time": 0.5}]}


def test_a_yolo_clock_on_the_frame_is_discarded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")

    def fake_hit(_media: Path, moment: float) -> bool:
        return True

    monkeypatch.setattr("workshop.vision._frame_has_detection", fake_hit)
    payload = vision_detections(media, 0.6)
    assert payload == {"detections": [{"time": 0.0}, {"time": 0.5}]}


def test_no_hits_are_an_empty_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr("workshop.vision._frame_has_detection", lambda _m, _t: False)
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
        "workshop.vision._run_qwen_batch",
        lambda _jsonl: pytest.fail("empty frames must not call Qwen"),
    )
    assert vision_events(()) == {"events": []}


def test_a_qwen_clock_is_discarded(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, str] = {}

    def fake_batch(jsonl: str) -> str:
        seen["jsonl"] = jsonl
        return (
            '{"custom_id": "frame-0", "response": {"body": {"choices": '
            '[{"message": {"content": "{\\"text\\": \\"goal\\", \\"time\\": 99, '
            '\\"start\\": 1, \\"end\\": 8}"}}]}}}'
        )

    monkeypatch.setenv("OPENROUTER", "test-key")
    monkeypatch.setattr("workshop.vision._run_qwen_batch", fake_batch)
    payload = vision_events((b"frame-bytes",))
    assert "Do not include timestamps" in seen["jsonl"]
    assert seen["jsonl"].index("system") < seen["jsonl"].index("image_url")
    assert payload == {"events": [{"text": "goal", "score": 1.0}]}
    signals = vision_signals(
        "job-vision-1",
        {"detections": [{"time": 70.0}]},
        payload,
    )
    assert signals[0].start == 70.0
    assert signals[0].metadata["label"] == "goal"


def test_a_missing_qwen_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER", raising=False)
    with pytest.raises(VisionError, match="OPENROUTER is not set"):
        vision_events((b"frame-bytes",))


def test_vision_from_media_names_hits_in_clock_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr(
        "workshop.vision.vision_detections",
        lambda _media, _duration: {
            "detections": [{"time": 70.0}, {"time": 80.0}],
        },
    )
    monkeypatch.setattr("workshop.vision._frame_bytes", lambda _media, moment: f"jpeg-{moment}".encode())

    def fake_batch(jsonl: str) -> str:
        assert "frame-0" in jsonl
        assert "frame-1" in jsonl
        return (
            '{"custom_id": "frame-1", "response": {"body": {"choices": '
            '[{"message": {"content": "{\\"text\\": \\"save\\"}"}}]}}}\n'
            '{"custom_id": "frame-0", "response": {"body": {"choices": '
            '[{"message": {"content": "{\\"text\\": \\"goal\\"}"}}]}}}'
        )

    monkeypatch.setattr("workshop.vision._run_qwen_batch", fake_batch)
    signals = vision_from_media("job-vision-1", media, 12.5)
    assert [s.start for s in signals] == [70.0, 80.0]
    assert [s.metadata["label"] for s in signals] == ["goal", "save"]


def test_a_bad_name_does_not_blank_the_other_frames(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr(
        "workshop.vision.vision_detections",
        lambda _media, _duration: {
            "detections": [{"time": 70.0}, {"time": 80.0}],
        },
    )
    monkeypatch.setattr(
        "workshop.vision._frame_bytes", lambda _media, moment: f"jpeg-{moment}".encode()
    )

    def fake_batch(_jsonl: str) -> str:
        return (
            '{"custom_id": "frame-0", "response": {"body": {"choices": '
            '[{"message": {"content": "not-json"}}]}}}\n'
            '{"custom_id": "frame-1", "response": {"body": {"choices": '
            '[{"message": {"content": "{\\"text\\": \\"save\\"}"}}]}}}'
        )

    monkeypatch.setattr("workshop.vision._run_qwen_batch", fake_batch)
    signals = vision_from_media("job-vision-1", media, 12.5)
    assert [s.start for s in signals] == [70.0, 80.0]
    assert signals[0].metadata == {}
    assert signals[1].metadata["label"] == "save"


def test_vision_from_media_keeps_clocks_when_qwen_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr(
        "workshop.vision.vision_detections",
        lambda _media, _duration: {"detections": [{"time": 70.0}]},
    )
    monkeypatch.setattr("workshop.vision._frame_bytes", lambda _media, _moment: b"jpeg")
    monkeypatch.delenv("OPENROUTER", raising=False)
    signals = vision_from_media("job-vision-1", media, 12.5)
    assert len(signals) == 1
    assert signals[0].kind is SignalKind.VISION
    assert signals[0].start == 70.0
    assert signals[0].end == 70.5
    assert signals[0].metadata == {}


def test_yolo_weights_load_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[str] = []

    class _FakeYOLO:
        def __init__(self, weights: str) -> None:
            built.append(weights)

        def predict(self, source: str, verbose: bool = False, device: str = "cpu"):
            return [type("Result", (), {"boxes": []})()]

    yolo._model.cache_clear()
    monkeypatch.setattr("ultralytics.YOLO", _FakeYOLO)
    frame = tmp_path / "frame.jpg"
    frame.write_bytes(b"jpeg")
    assert yolo.boxes_on(frame) is False
    assert yolo.boxes_on(frame) is False
    assert built == ["yolo11n.pt"]
    yolo._model.cache_clear()
