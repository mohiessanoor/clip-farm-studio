"""The worker. cook, run, and upload_run."""

import json
import logging

import psycopg
from psycopg.rows import dict_row

from config.credentials import (
    InstagramCredentials,
    RenderCredentials,
    TikTokCredentials,
    WorkerCredentials,
    YouTubeCredentials,
)
from domain.clip import Clip
from domain.decision import Decision
from domain.job import CurrentStep, Job, job_at_step, job_complete, job_fail
from domain.signal import Signal
from domain.source import PathSource, UrlSource
from domain.upload import Platform, UploadError
from ledger import (
    fetch_candidate_by_job,
    fetch_job,
    fetch_upload,
    save_decisions,
    save_job,
    save_signals,
    save_upload,
)


logger = logging.getLogger(__name__)
_worker_creds = WorkerCredentials()


def configure_worker_credentials(creds: WorkerCredentials) -> None:
    """Register scoped credentials popped once at worker startup."""
    global _worker_creds
    _worker_creds = creds


def _database_url() -> str:
    url = _worker_creds.rail.database_url if _worker_creds.rail is not None else None
    cleaned = (url or "").strip()
    if not cleaned:
        raise RuntimeError("DATABASE_URL is not set")
    return cleaned


def _redis_url() -> str | None:
    url = _worker_creds.rail.redis_url if _worker_creds.rail is not None else None
    cleaned = (url or "").strip()
    return cleaned or None


class CookError(Exception):
    """The worker could not produce an output file."""


def cook(
    job: Job,
    signals: tuple[Signal, ...] = (),
    *,
    creds: RenderCredentials | None = None,
    stream: str | None = None,
) -> tuple[tuple[Clip, ...], tuple[Decision, ...], tuple[Signal, ...]]:
    """A local file can enter the workshop. A URL is acquired first."""
    source = job.source
    from workshop.render import render_file
    from workshop.tray import label_from_source, render_tray

    effective = creds if creds is not None else _worker_creds.render
    label = (stream or "").strip() or label_from_source(source)

    if isinstance(source, UrlSource):
        if effective is None:
            raise CookError("script credentials are not configured")
        from workshop.acquire import acquire_url

        tray = render_tray(job.id, label)
        media = acquire_url(source.url, tray)
        return render_file(media, effective, job.id, signals, stream=label)
    if not isinstance(source, PathSource):
        raise CookError("source has not been acquired")
    if not source.path.is_file():
        raise CookError(f"source file is missing: {source.path}")
    if effective is None:
        raise CookError("script credentials are not configured")
    return render_file(source.path, effective, job.id, signals, stream=label)


def run(job_id: str) -> None:
    """Take one ledger id. Write PROCESSING, then COMPLETED or FAILED."""
    from rail.events import announce

    database_url = _database_url()
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        job = fetch_job(conn, job_id)
        if job is None:
            raise RuntimeError(f"job {job_id} is not in the ledger")
        working = job_at_step(job, CurrentStep.PROBE)
        save_job(conn, working)
        announce(working)
        try:
            seated = fetch_candidate_by_job(conn, job_id)
            stream = seated.creator if seated is not None else None
            output, decisions, signals = cook(working, stream=stream)
            save_signals(conn, job_id, signals)
            save_decisions(conn, job_id, decisions)
            finished = job_complete(working, output)
            save_job(conn, finished)
        except Exception as exc:
            conn.rollback()
            message = str(exc).strip() or exc.__class__.__name__
            failed = job_fail(working, message)
            save_job(conn, failed)
            announce(failed)
            try:
                _seat_a_replacement(job_id, message)
            except Exception as seat_exc:
                raise exc from seat_exc
            raise
        announce(finished)
    _hand_off(database_url)


def _hand_off(database_url: str) -> None:
    """Library, listings, and rsync for the finished cook. A failure never fails the job."""
    try:
        from handoff import run_once

        run_once(database_url=database_url)
    except Exception:
        logger.exception("handoff after cook failed; the job stays COMPLETED")


def _seat_a_replacement(job_id: str, reason: str) -> None:
    """A discovered cook that failed with a reason frees a seat. Fill it."""
    if not reason.strip():
        return
    import psycopg
    from psycopg.rows import dict_row
    from redis import Redis
    from rq import Queue

    from discovery.admit import replace_failed_stream
    from rail.queue import QUEUE_NAME, SERIALIZER

    database_url = _database_url()

    def open_book():
        return psycopg.connect(database_url, row_factory=dict_row)

    redis_url = _redis_url()
    queue = (
        Queue(QUEUE_NAME, connection=Redis.from_url(redis_url), serializer=SERIALIZER)
        if redis_url
        else None
    )
    replace_failed_stream(open_book, queue, job_id, reason=reason)


def _upload_credentials_for(
    platform: Platform,
) -> YouTubeCredentials | InstagramCredentials | TikTokCredentials:
    if platform is Platform.YOUTUBE:
        if _worker_creds.youtube is None:
            raise UploadError("YOUTUBE_REFRESH_TOKEN is not set")
        return _worker_creds.youtube
    if platform is Platform.INSTAGRAM:
        if _worker_creds.instagram is None:
            raise UploadError("INSTAGRAM_ACCESS_TOKEN is not set")
        return _worker_creds.instagram
    if platform is Platform.TIKTOK:
        if _worker_creds.tiktok is None:
            raise UploadError("UPLOAD_SESSION_DIR is not set")
        return _worker_creds.tiktok
    raise UploadError(f"{platform.value} publisher is missing")


def upload_run(job_id: str, clip_id: str, platform_value: str) -> None:
    """Post one clip. The publisher owns its badge. A failure leaves the job."""
    import asyncio

    from domain.upload import upload_failed, upload_posted
    from upload import publisher_for

    database_url = _database_url()
    platform = Platform(platform_value)
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        job = fetch_job(conn, job_id)
        upload = fetch_upload(conn, job_id, clip_id, platform_value)
        if job is None or upload is None:
            raise RuntimeError(f"upload {job_id} {clip_id} {platform_value} is not in the ledger")
        try:
            index = int(clip_id)
            if index < 0 or index >= len(job.clips):
                raise UploadError(f"clip {clip_id} is not on job {job_id}")
            clip = job.clips[index]
            creds = _upload_credentials_for(platform)
            public_url = asyncio.run(publisher_for(platform, creds)(clip))
        except Exception as exc:
            message = str(exc).strip() or exc.__class__.__name__
            save_upload(conn, upload_failed(upload, message))
            raise
        save_upload(conn, upload_posted(upload, public_url))

