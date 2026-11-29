"""The cook chooses windows after packing. It does not run ffmpeg here."""

from pathlib import Path

import pytest

from domain.clip import Clip
from domain.job import JobStatus, job_new
from domain.signal import Signal, SignalKind
from domain.source import path_source
from rail import cook, run
from workshop.render import main, signals_for_cut
from workshop.transcript import Transcript, Word


def test_render_file_cuts_the_chosen_windows() -> None:
    text = Path("workshop/render.py").read_text(encoding="utf-8")
    assert "read_chat_log(path, tray)" in text
    assert (
        "signals_for_cut(job_id, transcript, signals, chat_log=log, media=path, duration_seconds=probe.duration_seconds)"
        in text
    )
    assert "write_annotated(" in text
    assert "decisions_for_cut(legal_spans(transcript.words), signals)" in text
    assert text.index("write_annotated(") < text.index("decisions_for_cut(")
    assert text.index("cut_clips(") < text.index("frame_clips(")
    assert "align_script(script.parts, listen, wav, probe.duration_seconds, tray)" in text


def test_run_marks_the_job_failed_when_signals_cannot_be_saved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    job = job_new("job-rail-1", path_source(media, tmp_path))
    saved: list[object] = []
    clip = Clip(start=0, end=60, text="spoken", path=tmp_path / "clip_000.mp4")

    class _Conn:
        def __enter__(self) -> "_Conn":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def rollback(self) -> None:
            return None

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("db down")

    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setattr("rail.psycopg.connect", lambda *_args, **_kwargs: _Conn())
    monkeypatch.setattr("rail.fetch_job", lambda _conn, _job_id: job)
    monkeypatch.setattr("rail.cook", lambda _working: ((clip,), (), ()))
    monkeypatch.setattr("rail.save_signals", boom)
    monkeypatch.setattr("rail.save_job", lambda _conn, row: saved.append(row))
    monkeypatch.setattr("rail.announce", lambda _row: None)
    with pytest.raises(RuntimeError, match="db down"):
        run("job-rail-1")
    assert saved[-1].status is JobStatus.FAILED
    assert saved[-1].error == "db down"


def test_run_writes_signals_and_decisions_before_complete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    job = job_new("job-rail-1", path_source(media, tmp_path))
    clip = Clip(start=0, end=60, text="spoken", path=tmp_path / "clip_000.mp4")
    order: list[object] = []

    class _Conn:
        def __enter__(self) -> "_Conn":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def rollback(self) -> None:
            return None

    monkeypatch.setenv("DATABASE_URL", "postgresql://test")
    monkeypatch.setattr("rail.psycopg.connect", lambda *_args, **_kwargs: _Conn())
    monkeypatch.setattr("rail.fetch_job", lambda _conn, _job_id: job)
    monkeypatch.setattr("rail.cook", lambda _working: ((clip,), (), ()))
    monkeypatch.setattr(
        "rail.save_signals", lambda *_args, **_kwargs: order.append("signals")
    )
    monkeypatch.setattr(
        "rail.save_decisions", lambda *_args, **_kwargs: order.append("decisions")
    )
    monkeypatch.setattr(
        "rail.save_job",
        lambda _conn, row: order.append(row.status),
    )
    monkeypatch.setattr("rail.announce", lambda _row: None)
    run("job-rail-1")
    assert order == [
        JobStatus.PROCESSING,
        "signals",
        "decisions",
        JobStatus.COMPLETED,
    ]


def _transcript() -> Transcript:
    return Transcript(words=(Word(0.0, 0.4, "hello"), Word(0.4, 0.9, "world")))


def test_a_cli_cook_does_not_call_semantic(monkeypatch) -> None:
    called: list[object] = []
    monkeypatch.setattr(
        "workshop.render.semantic_from_transcript",
        lambda job_id, transcript: called.append(job_id) or (),
    )
    monkeypatch.setattr(
        "workshop.render.vision_from_media",
        lambda job_id, media, duration: called.append("vision") or (),
    )
    extra = (
        Signal(
            job_id="cli",
            kind=SignalKind.CHAT,
            start=0.0,
            end=1.0,
            score=0.2,
        ),
    )
    assert signals_for_cut(None, _transcript(), extra) == extra
    assert called == []


def test_a_job_cook_appends_semantic(monkeypatch) -> None:
    semantic = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.SEMANTIC,
            start=0.0,
            end=0.9,
            score=1.0,
        ),
    )
    stale = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.SEMANTIC,
            start=9.0,
            end=10.0,
            score=0.1,
        ),
    )
    chat = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.CHAT,
            start=0.0,
            end=1.0,
            score=0.2,
        ),
    )
    monkeypatch.setattr(
        "workshop.render.semantic_from_transcript",
        lambda job_id, transcript: semantic,
    )
    assert signals_for_cut("job-render-1", _transcript(), stale + chat) == semantic


def test_a_job_cook_appends_chat(monkeypatch) -> None:
    semantic = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.SEMANTIC,
            start=0.0,
            end=0.9,
            score=1.0,
        ),
    )
    chat = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.CHAT,
            start=70.0,
            end=71.0,
            score=0.8,
        ),
    )
    monkeypatch.setattr(
        "workshop.render.semantic_from_transcript",
        lambda job_id, transcript: semantic,
    )
    monkeypatch.setattr(
        "workshop.render.chat_from_log",
        lambda job_id, log: chat if log == "viewer: Pog" else (),
    )
    assert (
        signals_for_cut("job-render-1", _transcript(), (), chat_log="viewer: Pog")
        == semantic + chat
    )


def test_a_chat_failure_keeps_semantic(monkeypatch) -> None:
    from workshop.chat import ChatError

    semantic = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.SEMANTIC,
            start=0.0,
            end=0.9,
            score=1.0,
        ),
    )
    monkeypatch.setattr(
        "workshop.render.semantic_from_transcript",
        lambda job_id, transcript: semantic,
    )

    def boom(job_id: str, log: str):
        raise ChatError("chat export could not be read")

    monkeypatch.setattr("workshop.render.chat_from_log", boom)
    assert signals_for_cut("job-render-1", _transcript(), (), chat_log="bad") == semantic


def test_a_job_cook_appends_vision(monkeypatch, tmp_path: Path) -> None:
    semantic = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.SEMANTIC,
            start=0.0,
            end=0.9,
            score=1.0,
        ),
    )
    vision = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.VISION,
            start=70.0,
            end=70.5,
            score=1.0,
            metadata={"label": "goal"},
        ),
    )
    stale = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.VISION,
            start=1.0,
            end=1.5,
            score=0.1,
        ),
    )
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    seen: dict[str, object] = {}
    monkeypatch.setattr(
        "workshop.render.semantic_from_transcript",
        lambda job_id, transcript: semantic,
    )
    monkeypatch.setattr(
        "workshop.render.vision_from_media",
        lambda job_id, path, duration: seen.update(media=path, duration=duration) or vision,
    )
    assert (
        signals_for_cut(
            "job-render-1",
            _transcript(),
            stale,
            media=media,
            duration_seconds=12.5,
        )
        == semantic + vision
    )
    assert seen["media"] == media
    assert seen["duration"] == 12.5


def test_a_vision_failure_keeps_semantic(monkeypatch, tmp_path: Path) -> None:
    from workshop.vision import VisionError

    semantic = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.SEMANTIC,
            start=0.0,
            end=0.9,
            score=1.0,
        ),
    )
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    monkeypatch.setattr(
        "workshop.render.semantic_from_transcript",
        lambda job_id, transcript: semantic,
    )

    def boom(job_id: str, media: Path, duration_seconds: float):
        raise VisionError("not a file")

    monkeypatch.setattr("workshop.render.vision_from_media", boom)
    assert (
        signals_for_cut(
            "job-render-1",
            _transcript(),
            (),
            media=media,
            duration_seconds=12.5,
        )
        == semantic
    )


def test_cook_hands_signals_to_render(monkeypatch, tmp_path: Path) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    seen: dict[str, object] = {}
    clip = Clip(start=0, end=60, text="spoken", path=tmp_path / "clip_000.mp4")
    signals = (
        Signal(
            job_id="job-render-1",
            kind=SignalKind.SEMANTIC,
            start=10,
            end=20,
            score=0.8,
        ),
    )

    def fake_render(
        path: Path, job_id: str | None = None, signals: tuple = ()
    ) -> tuple[tuple[Clip, ...], tuple, tuple]:
        seen["path"] = path
        seen["job_id"] = job_id
        seen["signals"] = signals
        return (clip,), (), signals

    monkeypatch.setattr("workshop.render.render_file", fake_render)
    job = job_new("job-render-1", path_source(media, tmp_path))
    assert cook(job, signals) == ((clip,), (), signals)
    assert seen["path"] == media
    assert seen["job_id"] == "job-render-1"
    assert seen["signals"] == signals


def test_the_cli_prints_the_tray(capsys, monkeypatch, tmp_path: Path) -> None:
    tray = tmp_path / "render_abc"
    clip = Clip(0.0, 30.0, "hello there", tray / "clips" / "clip_000.mp4")
    monkeypatch.setattr(
        "workshop.render.render_file",
        lambda _path: ((clip,), (), ()),
    )
    assert main(["render.py", str(tmp_path / "show.mp4")]) == 0
    assert capsys.readouterr().out.strip() == str(tray)
