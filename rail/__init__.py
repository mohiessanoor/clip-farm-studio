"""The ticket on the conveyor. The till enqueues it. The worker process takes it."""

from rail.admit import RailUnreachable, file_job
from rail.events import announce, job_events_channel
from rail.queue import QUEUE_NAME, SERIALIZER, UPLOAD_QUEUE_NAME
from rail.worker import CookError, configure_worker_credentials, cook, run, upload_run

__all__ = [
    "QUEUE_NAME",
    "SERIALIZER",
    "UPLOAD_QUEUE_NAME",
    "CookError",
    "RailUnreachable",
    "announce",
    "configure_worker_credentials",
    "cook",
    "file_job",
    "job_events_channel",
    "run",
    "upload_run",
]
