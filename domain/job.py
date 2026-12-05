"""The ticket. Status is the coarse life; current_step is where the worker is."""

from dataclasses import dataclass, replace
from enum import Enum

from domain.clip import Clip
from domain.source import PathSource, Source


class JobError(Exception):
    """The job would be in an illegal state."""


class JobStatus(Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class CurrentStep(Enum):
    PROBE = "probe"
    EXTRACT = "extract"
    SCRIPT = "script"
    ALIGN = "align"
    CAPTIONS = "captions"
    RENDER = "render"


@dataclass(frozen=True)
class Job:
    id: str
    source: Source
    status: JobStatus
    current_step: CurrentStep | None
    clips: tuple[Clip, ...]
    error: str | None

#post init enforces the job's invariants. nonsense, impossible states not allowed.

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise JobError("job id is empty")
        if self.status is JobStatus.PENDING:
            if self.current_step is not None:
                raise JobError("PENDING with current_step is invalid")
            if self.clips:
                raise JobError("PENDING with clips is invalid")
            if self.error is not None:
                raise JobError("PENDING with error is invalid")
        elif self.status is JobStatus.PROCESSING:
            if self.current_step is None:
                raise JobError("PROCESSING without current_step")
            if self.clips:
                raise JobError("PROCESSING with clips")
            if self.error is not None:
                raise JobError("PROCESSING with error")
        elif self.status is JobStatus.COMPLETED:
            if not self.clips:
                raise JobError("COMPLETED without clips")
            if self.error is not None:
                raise JobError("COMPLETED with error")
            if self.current_step is None:
                raise JobError("COMPLETED without current_step")
        elif self.status is JobStatus.FAILED:
            if self.error is None or not self.error.strip():
                raise JobError("FAILED without error")

#transitions. you transition by replacing the job with a new job for reason of dataclass immutability.

def job_new(job_id: str, source: Source) -> Job:
    return Job(
        id=job_id,
        source=source,
        status=JobStatus.PENDING,
        current_step=None,
        clips=(),
        error=None,
    )


def job_at_step(job: Job, step: CurrentStep) -> Job:
    if job.status is JobStatus.COMPLETED:
        raise JobError("job is already completed")
    if job.status is JobStatus.FAILED:
        raise JobError("job is already failed")
    return replace(job, status=JobStatus.PROCESSING, current_step=step, clips=())


def job_complete(job: Job, clips: tuple[Clip, ...]) -> Job:
    if job.status is not JobStatus.PROCESSING:
        raise JobError("job is not processing")
    if not clips:
        raise JobError("COMPLETED without clips")
    return replace(
        job,
        status=JobStatus.COMPLETED,
        current_step=CurrentStep.RENDER,
        clips=clips,
        error=None,
    )


#normalization for json serialization. extract enum/class value to string. put it in defined type.
def job_snapshot(job: Job) -> dict[str, object]:
    source = job.source
    if isinstance(source, PathSource):
        source_view = {"sourceType": "path", "path": str(source.path)}
    else:
        source_view = {"sourceType": "url", "url": source.url}
    step = job.current_step
    return {
        "id": job.id,
        "source": source_view,
        "status": job.status.value,
        "current_step": None if step is None else step.value,
        "clips": [
            {
                "start": clip.start,
                "end": clip.end,
                "text": clip.text,
                "path": str(clip.path),
            }
            for clip in job.clips
        ],
        "error": job.error,
    }


ABANDONED_ERROR = "worker stopped before the job finished"


def job_abandoned(job: Job) -> Job:
    """A worker died mid-cook. Only a PROCESSING job can be abandoned."""
    if job.status is not JobStatus.PROCESSING:
        raise JobError("only a processing job can be abandoned")
    return job_fail(job, ABANDONED_ERROR)


def job_fail(job: Job, error: str) -> Job:
    if job.status is JobStatus.COMPLETED:
        raise JobError("completed job cannot fail")
    message = error.strip()
    if not message:
        raise JobError("FAILED without error")
    return replace(job, status=JobStatus.FAILED, clips=(), error=message)
