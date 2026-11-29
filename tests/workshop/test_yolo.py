"""YOLO loads once. ffmpeg is not run here."""

from pathlib import Path

import pytest

from workshop import yolo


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
