"""The cook chooses windows after packing. It does not run ffmpeg here."""

import os
from pathlib import Path

import pytest

from config.credentials import (
    ChatCredentials,
    RenderCredentials,
    ScriptCredentials,
    SemanticCredentials,
)
from domain.clip import Clip
from domain.job import JobStatus, job_new
from domain.signal import Signal, SignalKind
from domain.source import path_source
from rail import cook, run
from workshop.__main__ import main
from workshop.render import render_file, signals_for_cut
from workshop.transcript import Transcript, Word


def test_render_file_runs_the_walk_in_order(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from domain.decision import Chooser, Decision
    from domain.probe import AudioProbe, Probe, Ratio
    from domain.span import Span
    from workshop.script import Script

    media = tmp_path / "show.mp4"
    media.write_bytes(b"media")
    order: list[str] = []
    probe = Probe(
        width=1920,
        height=1080,
        sample_aspect_ratio="1:1",
        display_aspect_ratio="16:9",
        frame_rate=Ratio(30, 1),
        time_base=Ratio(1, 1000),
        duration_seconds=90.0,
        audio=AudioProbe(channels=2, sample_rate=48000, time_base=Ratio(1, 48000)),
    )
    transcript = Transcript(words=(Word(0.0, 30.0, "hello"), Word(30.0, 60.0, "world")))
    raw_span = Span(start=0.0, end=60.0, text="hello world")
    decision = Decision(span=raw_span, cells={}, score=0.0, chooser=Chooser.EVEN)
    cut_clip = Clip(start=0.0, end=60.0, text="hello world", path=tmp_path / "clip_000.mp4")
    nudged_clip = Clip(start=1.0, end=59.0, text="hello world", path=tmp_path / "clip_000.mp4")

    trays: list[Path] = []
    monkeypatch.setattr(
        "workshop.render.write_probe",
        lambda p, t: order.append("probe") or trays.append(t) or probe,
    )
    monkeypatch.setattr(
        "workshop.render.extract_audio", lambda p, t, pr: order.append("extract") or t / "audio.wav"
    )
    monkeypatch.setattr(
        "workshop.render.extract_listen_clips",
        lambda w, t, d: order.append("listen") or [t / "listen" / "clip_000.flac"],
    )
    monkeypatch.setattr(
        "workshop.render.script_from_clips",
        lambda l, t, c: order.append("script") or Script(text="hello world", parts=("hello world",)),
    )
    monkeypatch.setattr(
        "workshop.render.align_script",
        lambda parts, listen, wav, dur, tray: order.append("align") or transcript,
    )
    monkeypatch.setattr(
        "workshop.render.read_chat_log", lambda p, t: order.append("chat_log") or "viewer: Pog"
    )
    monkeypatch.setattr(
        "workshop.render.signals_for_cut", lambda *a, **kw: order.append("signals") or ()
    )
    monkeypatch.setattr(
        "workshop.render.write_annotated", lambda ann, t: order.append("annotated") or t / "a.json"
    )
    monkeypatch.setattr(
        "workshop.render.decisions_for_cut",
        lambda spans, sigs: order.append("decisions") or (decision,),
    )
    monkeypatch.setattr(
        "workshop.render.stack_layout_for", lambda p, pr: order.append("layout") or None
    )
    monkeypatch.setattr(
        "workshop.render.cut_clips", lambda p, spans, t, lay: order.append("cut") or (cut_clip,)
    )
    monkeypatch.setattr(
        "workshop.render.frame_clips",
        lambda clips, words, **kw: order.append("frame") or (nudged_clip,),
    )

    creds = RenderCredentials(script=ScriptCredentials(gemini_api_key="test"))
    clips, decisions, signals = render_file(media, creds, job_id="job-walk-1")

    assert order == [
        "probe",
        "extract",
        "listen",
        "script",
        "align",
        "chat_log",
        "signals",
        "annotated",
        "decisions",
        "layout",
        "cut",
        "frame",
    ]
    assert trays[0].is_absolute()
    assert clips == (nudged_clip,)
    assert decisions[0].span == Span(start=1.0, end=59.0, text="hello world")
    assert signals == ()


def test_render_file_fails_loudly_on_decision_clip_count_mismatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from domain.decision import Chooser, Decision
    from domain.probe import AudioProbe, Probe, Ratio
    from domain.span import Span
    from workshop.script import Script

    media = tmp_path / "show.mp4"
    media.write_bytes(b"media")
    probe = Probe(
        width=1920,
        height=1080,
        sample_aspect_ratio="1:1",
        display_aspect_ratio="16:9",
        frame_rate=Ratio(30, 1),
        time_base=Ratio(1, 1000),
        duration_seconds=90.0,
        audio=AudioProbe(channels=2, sample_rate=48000, time_base=Ratio(1, 48000)),
    )
    transcript = Transcript(words=(Word(0.0, 30.0, "hello"), Word(30.0, 60.0, "world")))
    d1 = Decision(span=Span(0.0, 30.0, "hello"), cells={}, score=0.0, chooser=Chooser.EVEN)
    d2 = Decision(span=Span(30.0, 60.0, "world"), cells={}, score=0.0, chooser=Chooser.EVEN)
    only_one = Clip(start=0.0, end=30.0, text="hello", path=tmp_path / "clip_000.mp4")

    monkeypatch.setattr("workshop.render.write_probe", lambda p, t: probe)
    monkeypatch.setattr("workshop.render.extract_audio", lambda p, t, pr: t / "audio.wav")
    monkeypatch.setattr("workshop.render.extract_listen_clips", lambda w, t, d: [t / "c.flac"])
    monkeypatch.setattr("workshop.render.script_from_clips", lambda l, t, c: Script(text="a", parts=("a",)))
    monkeypatch.setattr("workshop.render.align_script", lambda *a: transcript)
    monkeypatch.setattr("workshop.render.read_chat_log", lambda p, t: "")
    monkeypatch.setattr("workshop.render.signals_for_cut", lambda *a, **kw: ())
    monkeypatch.setattr("workshop.render.write_annotated", lambda ann, t: t / "a.json")
    monkeypatch.setattr("workshop.render.decisions_for_cut", lambda spans, sigs: (d1, d2))
    monkeypatch.setattr("workshop.render.stack_layout_for", lambda p, pr: None)
    monkeypatch.setattr("workshop.render.cut_clips", lambda p, spans, t, lay: (only_one,))
    monkeypatch.setattr("workshop.render.frame_clips", lambda clips, words, **kw: clips)

    creds = RenderCredentials(script=ScriptCredentials(gemini_api_key="test"))
    with pytest.raises(ValueError):
        render_file(media, creds, job_id="job-mismatch")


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

    from config.credentials import RailCredentials, WorkerCredentials

    monkeypatch.setattr(
        "rail.worker._worker_creds",
        WorkerCredentials(rail=RailCredentials(database_url="postgresql://test")),
    )
    monkeypatch.setattr("rail.worker.psycopg.connect", lambda *_args, **_kwargs: _Conn())
    monkeypatch.setattr("rail.worker.fetch_job", lambda _conn, _job_id: job)
    monkeypatch.setattr("rail.worker.cook", lambda _working: ((clip,), (), ()))
    monkeypatch.setattr("rail.worker.save_signals", boom)
    monkeypatch.setattr("rail.worker.save_job", lambda _conn, row: saved.append(row))
    monkeypatch.setattr("rail.events.announce", lambda _row: None)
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

    from config.credentials import RailCredentials, WorkerCredentials

    monkeypatch.setattr(
        "rail.worker._worker_creds",
        WorkerCredentials(rail=RailCredentials(database_url="postgresql://test")),
    )
    monkeypatch.setattr("rail.worker.psycopg.connect", lambda *_args, **_kwargs: _Conn())
    monkeypatch.setattr("rail.worker.fetch_job", lambda _conn, _job_id: job)
    monkeypatch.setattr("rail.worker.cook", lambda _working: ((clip,), (), ()))
    monkeypatch.setattr(
        "rail.worker.save_signals", lambda *_args, **_kwargs: order.append("signals")
    )
    monkeypatch.setattr(
        "rail.worker.save_decisions", lambda *_args, **_kwargs: order.append("decisions")
    )
    monkeypatch.setattr(
        "rail.worker.save_job",
        lambda _conn, row: order.append(row.status),
    )
    monkeypatch.setattr("rail.events.announce", lambda _row: None)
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
        lambda job_id, transcript, creds: called.append(job_id) or (),
    )
    monkeypatch.setattr(
        "workshop.render.vision_from_media",
        lambda job_id, media, duration, creds=None: called.append("vision") or (),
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
        lambda job_id, transcript, creds: semantic,
    )
    assert (
        signals_for_cut(
            "job-render-1",
            _transcript(),
            stale + chat,
            semantic_creds=SemanticCredentials(gemini_api_key="test"),
        )
        == semantic
    )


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
        lambda job_id, transcript, creds: semantic,
    )
    monkeypatch.setattr(
        "workshop.render.chat_from_log",
        lambda job_id, log, creds: chat if log == "viewer: Pog" else (),
    )
    assert (
        signals_for_cut(
            "job-render-1",
            _transcript(),
            (),
            chat_log="viewer: Pog",
            semantic_creds=SemanticCredentials(gemini_api_key="test"),
            chat_creds=ChatCredentials(deepseek_api_key="test"),
        )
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
        lambda job_id, transcript, creds: semantic,
    )

    def boom(job_id: str, log: str, creds: object):
        raise ChatError("chat export could not be read")

    monkeypatch.setattr("workshop.render.chat_from_log", boom)
    assert (
        signals_for_cut(
            "job-render-1",
            _transcript(),
            (),
            chat_log="bad",
            semantic_creds=SemanticCredentials(gemini_api_key="test"),
            chat_creds=ChatCredentials(deepseek_api_key="test"),
        )
        == semantic
    )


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
        lambda job_id, transcript, creds: semantic,
    )
    monkeypatch.setattr(
        "workshop.render.vision_from_media",
        lambda job_id, path, duration, creds=None: seen.update(media=path, duration=duration)
        or vision,
    )
    assert (
        signals_for_cut(
            "job-render-1",
            _transcript(),
            stale,
            media=media,
            duration_seconds=12.5,
            semantic_creds=SemanticCredentials(gemini_api_key="test"),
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
        lambda job_id, transcript, creds: semantic,
    )

    def boom(job_id: str, media: Path, duration_seconds: float, creds: object = None):
        raise VisionError("not a file")

    monkeypatch.setattr("workshop.render.vision_from_media", boom)
    assert (
        signals_for_cut(
            "job-render-1",
            _transcript(),
            (),
            media=media,
            duration_seconds=12.5,
            semantic_creds=SemanticCredentials(gemini_api_key="test"),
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
    render_creds = RenderCredentials(script=ScriptCredentials(gemini_api_key="test-key"))

    def fake_render(
        path: Path,
        creds: RenderCredentials,
        job_id: str | None = None,
        signals: tuple = (),
    ) -> tuple[tuple[Clip, ...], tuple, tuple]:
        seen["path"] = path
        seen["creds"] = creds
        seen["job_id"] = job_id
        seen["signals"] = signals
        return (clip,), (), signals

    monkeypatch.setattr("workshop.render.render_file", fake_render)
    job = job_new("job-render-1", path_source(media, tmp_path))
    assert cook(job, signals, creds=render_creds) == ((clip,), (), signals)
    assert seen["path"] == media
    assert seen["creds"] is render_creds
    assert seen["job_id"] == "job-render-1"
    assert seen["signals"] == signals


def test_cook_checks_script_credentials_before_acquiring_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from domain.source import url_source
    from rail import CookError, configure_worker_credentials
    from config.credentials import WorkerCredentials

    configure_worker_credentials(WorkerCredentials())
    monkeypatch.setattr(
        "workshop.acquire.acquire_url",
        lambda *_args, **_kwargs: pytest.fail("must not download before checking credentials"),
    )
    job = job_new("job-url-nocreds", url_source("https://example.com/vod"))
    with pytest.raises(CookError, match="script credentials are not configured"):
        cook(job)


def test_the_cli_prints_the_tray(capsys, monkeypatch, tmp_path: Path) -> None:
    tray = tmp_path / "render_abc"
    clip = Clip(0.0, 30.0, "hello there", tray / "clips" / "clip_000.mp4")
    monkeypatch.setattr("workshop.__main__.envfile.load_env", lambda: None)
    monkeypatch.setenv("GEMINI_API_KEY", "cli-secret-key")
    monkeypatch.setattr(
        "workshop.__main__.render_file",
        lambda _path, _creds: ((clip,), (), ()),
    )
    assert main(["workshop", str(tmp_path / "show.mp4")]) == 0
    assert "GEMINI_API_KEY" not in os.environ
    assert capsys.readouterr().out.strip() == str(tray)


def test_render_module_does_not_import_env_loader() -> None:
    import ast

    tree = ast.parse(Path("workshop/render.py").read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert "config.env" not in imported
    assert "config.loader" not in imported
