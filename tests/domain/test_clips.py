"""A finished job holds clips. An empty list is not a finished job."""

from pathlib import Path

import pytest

from domain.clip import Clip
from domain.job import CurrentStep, JobError, JobStatus, job_at_step, job_complete, job_new
from domain.source import url_source


def _processing():
    return job_at_step(job_new("abc123", url_source("https://example.com/a.mp4")), CurrentStep.RENDER)


def _clip(path: Path) -> Clip:
    return Clip(start=0, end=60, text="w0 w1", path=path)


def test_completed_without_clips_is_illegal() -> None:
    with pytest.raises(JobError):
        job_complete(_processing(), ())


def test_one_clip_can_complete(tmp_path: Path) -> None:
    clip = _clip(tmp_path / "clip_000.mp4")
    job = job_complete(_processing(), (clip,))
    assert job.status is JobStatus.COMPLETED
    assert job.clips == (clip,)
