from pathlib import Path

import pytest

from domain.clip import Clip
from domain.job import (
    ABANDONED_ERROR,
    CurrentStep,
    Job,
    JobError,
    JobStatus,
    job_abandoned,
    job_at_step,
    job_complete,
    job_fail,
    job_new,
)
from domain.source import url_source


def _pending():
    return job_new("abc123", url_source("https://example.com/a.mp4"))


def test_new_job_is_pending() -> None:
    job = _pending()
    assert job.status is JobStatus.PENDING
    assert job.current_step is None
    assert job.clips == ()
    assert job.error is None


def test_a_processing_job_can_be_abandoned() -> None:
    abandoned = job_abandoned(job_at_step(_pending(), CurrentStep.ALIGN))
    assert abandoned.status is JobStatus.FAILED
    assert abandoned.error == ABANDONED_ERROR
    assert abandoned.current_step is CurrentStep.ALIGN


def test_only_a_processing_job_can_be_abandoned() -> None:
    with pytest.raises(JobError):
        job_abandoned(_pending())


def test_completed_without_output_is_illegal() -> None:
    with pytest.raises(JobError):
        Job(
            id="abc123",
            source=url_source("https://example.com/a.mp4"),
            status=JobStatus.COMPLETED,
            current_step=CurrentStep.RENDER,
            clips=(),
            error=None,
        )


def test_failed_without_error_is_illegal() -> None:
    with pytest.raises(JobError):
        Job(
            id="abc123",
            source=url_source("https://example.com/a.mp4"),
            status=JobStatus.FAILED,
            current_step=CurrentStep.SCRIPT,
            clips=(),
            error=None,
        )


def test_processing_without_step_is_illegal() -> None:
    with pytest.raises(JobError):
        Job(
            id="abc123",
            source=url_source("https://example.com/a.mp4"),
            status=JobStatus.PROCESSING,
            current_step=None,
            clips=(),
            error=None,
        )


def _clip(path: Path) -> Clip:
    return Clip(start=0, end=60, text="spoken", path=path)


def test_at_step_then_complete(tmp_path: Path) -> None:
    clip = _clip(tmp_path / "clip_000.mp4")
    job = job_at_step(_pending(), CurrentStep.PROBE)
    assert job.status is JobStatus.PROCESSING
    job = job_at_step(job, CurrentStep.ALIGN)
    job = job_complete(job, (clip,))
    assert job.status is JobStatus.COMPLETED
    assert job.current_step is CurrentStep.RENDER
    assert job.clips == (clip,)


def test_complete_while_pending_is_illegal() -> None:
    with pytest.raises(JobError):
        job_complete(_pending(), (_clip(Path("clip_000.mp4")),))


def test_fail_keeps_step() -> None:
    job = job_at_step(_pending(), CurrentStep.SCRIPT)
    failed = job_fail(job, "gemini request failed")
    assert failed.status is JobStatus.FAILED
    assert failed.current_step is CurrentStep.SCRIPT
    assert failed.error == "gemini request failed"


def test_completed_cannot_fail(tmp_path: Path) -> None:
    job = job_complete(
        job_at_step(_pending(), CurrentStep.RENDER),
        (_clip(tmp_path / "clip_000.mp4"),),
    )
    with pytest.raises(JobError):
        job_fail(job, "too late")
