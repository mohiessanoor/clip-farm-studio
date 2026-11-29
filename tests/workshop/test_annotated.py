"""The annotated script is one clock. It is not a cut list."""

from pathlib import Path

from domain.signal import Signal, SignalKind
from workshop.annotated import annotated_script, annotated_snapshot, write_annotated
from workshop.transcript import Transcript, Word


def test_signals_are_laid_on_the_transcript_clock() -> None:
    transcript = Transcript(words=(Word(0.0, 0.4, "hello"), Word(0.4, 0.9, "world")))
    later = Signal(
        job_id="job-1",
        kind=SignalKind.VISION,
        start=70.0,
        end=70.5,
        score=1.0,
        metadata={"label": "goal"},
    )
    earlier = Signal(
        job_id="job-1",
        kind=SignalKind.CHAT,
        start=12.0,
        end=13.0,
        score=0.8,
    )
    script = annotated_script(transcript, (later, earlier))
    assert script.transcript is transcript
    assert [signal.kind for signal in script.signals] == [SignalKind.CHAT, SignalKind.VISION]
    snapshot = annotated_snapshot(script)
    assert snapshot["words"] == [
        {"start": 0.0, "end": 0.4, "text": "hello"},
        {"start": 0.4, "end": 0.9, "text": "world"},
    ]
    assert snapshot["signals"][0]["kind"] == "chat"
    assert snapshot["signals"][0]["start"] == 12.0
    assert snapshot["signals"][1]["kind"] == "vision"


def test_a_missing_spine_is_still_a_script() -> None:
    transcript = Transcript(words=(Word(0.0, 0.4, "hello"),))
    script = annotated_script(transcript, ())
    assert script.signals == ()
    assert annotated_snapshot(script)["signals"] == []


def test_write_annotated_is_json_in_the_tray(tmp_path: Path) -> None:
    transcript = Transcript(words=(Word(0.0, 0.4, "hello"),))
    script = annotated_script(transcript, ())
    path = write_annotated(script, tmp_path)
    assert path == tmp_path / "annotated.json"
    assert '"words"' in path.read_text(encoding="utf-8")
