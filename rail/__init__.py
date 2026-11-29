"""The ticket on the conveyor. The till enqueues it. The worker process takes it."""

import json
import os

import envfile

envfile.load_env()
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from domain.clip import Clip
from domain.job import CurrentStep, Job, job_at_step, job_complete, job_fail, job_snapshot
from domain.signal import Signal
from domain.source import PathSource, UrlSource
from ledger import (
    fetch_job,
    fetch_signals,
    fetch_upload,
    save_decisions,
    save_job,
    save_signals,
    save_upload,
)
from workshop.select import Decision

QUEUE_NAME = "studio"
SERIALIZER = "json"


def job_events_channel(job_id: str) -> str:
    return f"studio:job:{job_id}"


def announce(job: Job) -> None:
    """Tell listeners the row changed. A missed shout does not change the row."""
    redis_url = os.environ.get("REDIS_URL")
    if not redis_url:
        return
    from redis import Redis

    client = Redis.from_url(redis_url)
    try:
        client.publish(job_events_channel(job.id), json.dumps(job_snapshot(job)))
    except Exception:
        return
    finally:
        client.close()


class CookError(Exception):
    """The worker could not produce an output file."""


def cook(
    job: Job, signals: tuple[Signal, ...] = ()
) -> tuple[tuple[Clip, ...], tuple[Decision, ...], tuple[Signal, ...]]:
    """A local file can enter the workshop. A URL is acquired first."""
    source = job.source
    from workshop.render import render_file

    if isinstance(source, UrlSource):
        from workshop.acquire import acquire_url

        tray = Path("out") / f"render_{job.id}"
        media = acquire_url(source.url, tray)
        return render_file(media, job.id, signals)
    if not isinstance(source, PathSource):
        raise CookError("source has not been acquired")
    if not source.path.is_file():
        raise CookError(f"source file is missing: {source.path}")
    return render_file(source.path, job.id, signals)


def run(job_id: str) -> None:
    """Take one ledger id. Write PROCESSING, then COMPLETED or FAILED."""
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        job = fetch_job(conn, job_id)
        if job is None:
            raise RuntimeError(f"job {job_id} is not in the ledger")
        working = job_at_step(job, CurrentStep.PROBE)
        save_job(conn, working)
        announce(working)
        try:
            output, decisions, signals = cook(working, fetch_signals(conn, job_id))
        except Exception as exc:
            message = str(exc).strip() or exc.__class__.__name__
            failed = job_fail(working, message)
            save_job(conn, failed)
            announce(failed)
            raise
        save_signals(conn, job_id, signals)
        save_decisions(conn, job_id, decisions)
        finished = job_complete(working, output)
        save_job(conn, finished)
        announce(finished)


def upload_run(job_id: str, clip_id: str, platform_value: str) -> None:
    """Post one clip. The publisher owns its badge. A failure leaves the job."""
    import asyncio

    from domain.upload import Platform, upload_failed, upload_posted
    from workshop.upload import publisher_for

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")
    platform = Platform(platform_value)
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        job = fetch_job(conn, job_id)
        upload = fetch_upload(conn, job_id, clip_id, platform_value)
        if job is None or upload is None:
            raise RuntimeError(f"upload {job_id} {clip_id} {platform_value} is not in the ledger")
        clip = job.clips[int(clip_id)]
        try:
            public_url = asyncio.run(publisher_for(platform)(clip))
        except Exception as exc:
            message = str(exc).strip() or exc.__class__.__name__
            save_upload(conn, upload_failed(upload, message))
            raise
        save_upload(conn, upload_posted(upload, public_url))
