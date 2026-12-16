"""One filing rule. The till and discovery both call it."""

import ast
from contextlib import contextmanager
from pathlib import Path

import pytest
from redis.exceptions import RedisError

from domain.job import job_new
from domain.source import url_source
from rail.admit import RailUnreachable, file_job

ROOT = Path(__file__).resolve().parents[2]


class _Book:
    def __init__(self) -> None:
        self.opened = 0

    @contextmanager
    def __call__(self):
        self.opened += 1
        yield object()


class _Queue:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[object, tuple[object, ...], dict[str, object]]] = []

    def enqueue(self, func: object, *args: object, **kwargs: object) -> None:
        self.calls.append((func, args, kwargs))
        if self.error is not None:
            raise self.error


def _job():
    return job_new("job-file-1", url_source("https://example.com/a.mp4"))


def test_a_full_queue_inserts_nothing_and_enqueues_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    book = _Book()
    queue = _Queue()
    monkeypatch.setattr("rail.admit.admit_job", lambda conn, job, limit: False)
    monkeypatch.setattr(
        "rail.admit.delete_pending_job",
        lambda *_args: pytest.fail("a refused job has no row to delete"),
    )
    assert file_job(book, queue, _job(), waiting_limit=5, job_timeout=10) is False
    assert queue.calls == []
    assert book.opened == 1


def test_a_filed_job_is_enqueued_once(monkeypatch: pytest.MonkeyPatch) -> None:
    book = _Book()
    queue = _Queue()
    seen: list[object] = []
    monkeypatch.setattr(
        "rail.admit.admit_job",
        lambda conn, job, limit: seen.append((job.id, limit)) or True,
    )
    filed = file_job(book, queue, _job(), waiting_limit=5, job_timeout=120)
    assert filed is True
    assert seen == [("job-file-1", 5)]
    _func, args, kwargs = queue.calls[0]
    assert args == ("job-file-1",)
    assert kwargs == {"job_timeout": 120}
    assert book.opened == 1


def test_a_manual_admit_has_no_cap_and_goes_to_the_front(monkeypatch: pytest.MonkeyPatch) -> None:
    book = _Book()
    queue = _Queue()
    seen: list[object] = []
    monkeypatch.setattr(
        "rail.admit.admit_job",
        lambda conn, job, limit: seen.append((job.id, limit)) or True,
    )
    filed = file_job(
        book, queue, _job(), waiting_limit=None, at_front=True, job_timeout=120
    )
    assert filed is True
    assert seen == [("job-file-1", None)]
    _func, args, kwargs = queue.calls[0]
    assert args == ("job-file-1",)
    assert kwargs == {"job_timeout": 120, "at_front": True}


def test_a_dead_rail_removes_the_row(monkeypatch: pytest.MonkeyPatch) -> None:
    book = _Book()
    queue = _Queue(RedisError("redis down"))
    removed: list[str] = []
    monkeypatch.setattr("rail.admit.admit_job", lambda conn, job, limit: True)
    monkeypatch.setattr(
        "rail.admit.delete_pending_job",
        lambda conn, job_id: removed.append(job_id),
    )
    with pytest.raises(RailUnreachable, match="rail unreachable"):
        file_job(book, queue, _job(), waiting_limit=5, job_timeout=10)
    assert removed == ["job-file-1"]
    assert book.opened == 2


def test_the_till_does_not_file_a_job_itself() -> None:
    tree = ast.parse((ROOT / "door" / "jobs.py").read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    assert "file_job" in names
    assert not names & {"admit_job", "delete_pending_job", "enqueue"}
