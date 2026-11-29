import pytest

from domain.signal import Signal, SignalError, SignalKind, signal_snapshot


def test_signal_requires_a_job_id() -> None:
    with pytest.raises(SignalError, match="signal job id is empty"):
        Signal(
            job_id="",
            kind=SignalKind.SEMANTIC,
            start=10,
            end=20,
            score=0.5,
        )


def test_signal_requires_a_legal_window() -> None:
    with pytest.raises(SignalError, match="signal end is not after start"):
        Signal(
            job_id="abc123",
            kind=SignalKind.CHAT,
            start=20,
            end=20,
            score=0.5,
        )


def test_signal_requires_a_non_negative_score() -> None:
    with pytest.raises(SignalError, match="signal score is negative"):
        Signal(
            job_id="abc123",
            kind=SignalKind.VISION,
            start=5,
            end=6,
            score=-0.01,
        )


def test_signal_snapshot_shape() -> None:
    signal = Signal(
        job_id="abc123",
        kind=SignalKind.SEMANTIC,
        start=12.5,
        end=30.0,
        score=0.83,
        metadata={"model": "gemini-3.1-flash-lite", "passage": "big moment"},
    )
    assert signal_snapshot(signal) == {
        "job_id": "abc123",
        "kind": "semantic",
        "start": 12.5,
        "end": 30.0,
        "score": 0.83,
        "metadata": {"model": "gemini-3.1-flash-lite", "passage": "big moment"},
    }
