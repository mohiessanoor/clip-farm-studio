"""The till. Mints a pending job, files it in Postgres, and hangs the id on Redis."""

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from collections.abc import Callable
from typing import Annotated, Literal, Union

from fastapi import FastAPI
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, ConfigDict, Field
from redis import Redis
from rq import Queue

from ledger import ensure_schema
from rail import QUEUE_NAME, SERIALIZER, UPLOAD_QUEUE_NAME
from rail.admit import JOB_TIMEOUT_SECONDS, WAITING_LIMIT
from rail.sweep import sweep_stale_jobs

logger = logging.getLogger(__name__)

# RQ kills a cook at the fuse. A PROCESSING row older than the fuse plus grace has no worker.
STALE_AFTER_SECONDS = JOB_TIMEOUT_SECONDS + 10 * 60
SWEEP_INTERVAL_SECONDS = 60.0

# Ten connections cover the threadpool's concurrent requests and the open SSE polls.
POOL_MAX_SIZE = 10
POOL_OPEN_TIMEOUT_SECONDS = 10.0


class PathRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sourceType: Literal["path"]
    path: str


class UrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sourceType: Literal["url"]
    url: str


JobRequest = Annotated[Union[PathRequest, UrlRequest], Field(discriminator="sourceType")]


class UploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Literal["youtube", "instagram", "tiktok"]


TERMINAL = {"COMPLETED", "FAILED"}


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def sse_html(event: str, markup: str) -> str:
    """SSE event whose data is HTML (for HTMX ``sse-swap``)."""
    text = markup if markup is not None else ""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    data_lines = "\n".join(f"data: {line}" for line in normalized.split("\n"))
    return f"event: {event}\n{data_lines}\n\n"


def db_connection(app: FastAPI):
    """One pooled connection for one request. The block commits, or rolls back on an error."""
    return app.state.pool.connection()


async def _sweep_forever(
    database_url: str, redis_url: str | None, interval_seconds: float
) -> None:
    """A dead worker cannot mark its own job. This loop does, then sleeps."""
    while True:
        try:
            await asyncio.to_thread(
                sweep_stale_jobs, database_url, STALE_AFTER_SECONDS, redis_url
            )
        except Exception:
            # A missed sweep changes no row. The next pass tries again.
            logger.exception("sweep of stale jobs failed")
        await asyncio.sleep(interval_seconds)


def create_app(
    media_root: Path,
    database_url: str,
    redis_url: str | None = None,
    sweep_interval_seconds: float | None = None,
    *,
    sync_clip: Callable[[Path], None] | None = None,
) -> FastAPI:
    """One till. Postgres keeps the row. Redis gets only the id, and only after the row commits.

    A sweep interval turns on the background sweep of stale PROCESSING jobs.
    """
    from door.health import mount_health
    from door.jobs import mount_jobs
    from door.page import mount_page
    from door.search import mount_search
    from door.uploads import mount_uploads

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        pool = ConnectionPool(
            database_url,
            min_size=1,
            max_size=POOL_MAX_SIZE,
            kwargs={"row_factory": dict_row},
            open=False,
        )
        pool.open(wait=True, timeout=POOL_OPEN_TIMEOUT_SECONDS)
        with pool.connection() as conn:
            ensure_schema(conn)
        redis = Redis.from_url(redis_url) if redis_url else None
        sweeper = None
        try:
            app.state.pool = pool
            app.state.redis_url = redis_url
            app.state.queue = (
                Queue(QUEUE_NAME, connection=redis, serializer=SERIALIZER) if redis else None
            )
            app.state.upload_queue = (
                Queue(UPLOAD_QUEUE_NAME, connection=redis, serializer=SERIALIZER)
                if redis
                else None
            )
            if sweep_interval_seconds is not None:
                sweeper = asyncio.create_task(
                    _sweep_forever(database_url, redis_url, sweep_interval_seconds)
                )
            yield
        finally:
            if sweeper is not None:
                sweeper.cancel()
                with suppress(asyncio.CancelledError):
                    await sweeper
            pool.close()
            if redis is not None:
                redis.close()

    app = FastAPI(lifespan=lifespan)
    app.state.sync_clip = sync_clip
    app.state.pending_link = None
    app.state.file_grant = None
    mount_health(app)
    mount_jobs(app, media_root)
    mount_uploads(app)
    mount_search(app)
    mount_page(app)
    return app


def _media_root() -> Path:
    raw = os.environ.get("MEDIA_ROOT")
    if raw:
        return Path(raw)
    return Path("media")


def _database_url() -> str:
    return os.environ.get(
        "DATABASE_URL",
        "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline",
    )


def _redis_url() -> str:
    return os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")


def _sweep_interval() -> float:
    raw = os.environ.get("SWEEP_INTERVAL_SECONDS")
    return float(raw) if raw else SWEEP_INTERVAL_SECONDS


app = create_app(_media_root(), _database_url(), _redis_url(), _sweep_interval())
