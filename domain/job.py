"""The ticket. Status is the coarse life; current_step is where the worker is."""

from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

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
    output_path: Path | None
    error: str | None

#post init enforces the job's invariants. nonsense, impossible states not allowed.

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise JobError("job id is empty")
        if self.status is JobStatus.PENDING:
            if self.current_step is not None:
                raise JobError("PENDING with current_step is invalid")
            if self.output_path is not None:
                raise JobError("PENDING with output path is invalid")
            if self.error is not None:
                raise JobError("PENDING with error is invalid")
        elif self.status is JobStatus.PROCESSING:
            if self.current_step is None:
                raise JobError("PROCESSING without current_step")
            if self.output_path is not None:
                raise JobError("PROCESSING with output path")
            if self.error is not None:
                raise JobError("PROCESSING with error")
        elif self.status is JobStatus.COMPLETED:
            if self.output_path is None:
                raise JobError("COMPLETED without output path")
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
        output_path=None,
        error=None,
    )


def job_at_step(job: Job, step: CurrentStep) -> Job:
    if job.status is JobStatus.COMPLETED:
        raise JobError("job is already completed")
    if job.status is JobStatus.FAILED:
        raise JobError("job is already failed")
    return replace(job, status=JobStatus.PROCESSING, current_step=step)


def job_complete(job: Job, output_path: Path) -> Job:
    if job.status is not JobStatus.PROCESSING:
        raise JobError("job is not processing")
    return replace(
        job,
        status=JobStatus.COMPLETED,
        current_step=CurrentStep.RENDER,
        output_path=output_path,
        error=None,
    )


#normalization for json serialization. extract enum/class value to string. put it in defined type.
def job_snapshot(job: Job) -> dict:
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
        "output_path": None if job.output_path is None else str(job.output_path),
        "error": job.error,
    }


def job_fail(job: Job, error: str) -> Job:
    if job.status is JobStatus.COMPLETED:
        raise JobError("completed job cannot fail")
    message = error.strip()
    if not message:
        raise JobError("FAILED without error")
    return replace(job, status=JobStatus.FAILED, output_path=None, error=message)
