"""The till. Mints a pending job, files it in Postgres, and hangs the id on Redis."""

import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal, Union

import psycopg
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field
from redis import Redis
from redis.exceptions import RedisError
from rq import Queue

from domain.job import job_new, job_snapshot
from domain.source import SourceError, path_source, url_source
from domain.upload import Platform, UploadError, request_upload, upload_snapshot
from ledger import count_waiting, ensure_schema, fetch_job, fetch_upload, insert_job, save_upload
from rail import QUEUE_NAME, SERIALIZER, job_events_channel, run, upload_run

# RQ's default fuse is 180 seconds. A full cook outlives that.
JOB_TIMEOUT_SECONDS = 2 * 60 * 60


class PathRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sourceType: Literal["path"]
    path: str


class UrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sourceType: Literal["url"]
    url: str

#so you dont have to if body[sourcetype] spagetthi code...

JobRequest = Annotated[
    Union[PathRequest, UrlRequest], Field(discriminator="sourceType")
]


class UploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Literal["youtube", "instagram", "tiktok"]

TERMINAL = {"COMPLETED", "FAILED"}
WAITING_LIMIT = 5


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


#dependency injection for testing. inject the media root, the database url, and the rail.
def create_app(media_root: Path, database_url: str, redis_url: str | None = None) -> FastAPI:
    """One till. Postgres keeps the row. Redis gets only the id, and only after the row commits."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = psycopg.connect(database_url, row_factory=dict_row)
        redis = Redis.from_url(redis_url) if redis_url else None
        try:
            ensure_schema(conn)
            app.state.db = conn
            app.state.redis_url = redis_url
            app.state.queue = (
                Queue(QUEUE_NAME, connection=redis, serializer=SERIALIZER) if redis else None
            )
            yield
        finally:
            conn.close()
            if redis is not None:
                redis.close()

    app = FastAPI(lifespan=lifespan)

    @app.get("/health")
    def health_check():
        return {"ok": True}


    #id only instead of object to prevent syncronization issues with the database.

    @app.post("/jobs")
    def create_job(body: JobRequest):
        try:
            if isinstance(body, PathRequest):
                source = path_source(Path(body.path), media_root)
            else:
                source = url_source(body.url)
        except SourceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if count_waiting(app.state.db) >= WAITING_LIMIT:
            app.state.db.rollback()
            raise HTTPException(status_code=429, detail="too many jobs waiting")
        job = job_new(uuid.uuid4().hex, source)
        insert_job(app.state.db, job)
        if app.state.queue is not None:
            try:
                app.state.queue.enqueue(run, job.id, job_timeout=JOB_TIMEOUT_SECONDS)
            except RedisError as exc:
                raise HTTPException(status_code=503, detail="rail unreachable") from exc
        return {"id": job.id}

    @app.post("/jobs/{job_id}/clips/{clip_id}/upload")
    def create_upload(job_id: str, clip_id: str, body: UploadRequest):
        job = fetch_job(app.state.db, job_id)
        if job is None or not clip_id.isdigit() or int(clip_id) >= len(job.clips):
            raise HTTPException(status_code=404, detail="clip not found")
        clip = job.clips[int(clip_id)]
        if not clip.path.is_file():
            raise HTTPException(status_code=400, detail="clip file is missing")
        platform = Platform(body.platform)
        current = fetch_upload(app.state.db, job_id, clip_id, platform.value)
        try:
            upload = request_upload(current, job_id, clip_id, platform)
        except UploadError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        save_upload(app.state.db, upload)
        if app.state.queue is not None:
            try:
                app.state.queue.enqueue(
                    upload_run,
                    job_id,
                    clip_id,
                    platform.value,
                    job_timeout=JOB_TIMEOUT_SECONDS,
                )
            except RedisError as exc:
                raise HTTPException(status_code=503, detail="rail unreachable") from exc
        return upload_snapshot(upload)

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str):
        job = fetch_job(app.state.db, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job_snapshot(job)

    @app.get("/jobs/{job_id}/events")
    def job_events(job_id: str):
        job = fetch_job(app.state.db, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")

        def generate():
            # A second connection. Pub/sub holds the first for as long as this window is open.
            redis = Redis.from_url(app.state.redis_url) if app.state.redis_url else None
            pubsub = None
            try:
                if redis is not None:
                    pubsub = redis.pubsub(ignore_subscribe_messages=True)
                    pubsub.subscribe(job_events_channel(job_id))
                current = fetch_job(app.state.db, job_id)
                if current is None:
                    return
                last = job_snapshot(current)
                yield sse(last["status"], last)
                if last["status"] in TERMINAL or pubsub is None:
                    return
                while True:
                    message = pubsub.get_message(timeout=0.5)
                    if message and message.get("type") == "message":
                        raw = message["data"]
                        if isinstance(raw, bytes):
                            raw = raw.decode()
                        payload = json.loads(raw)
                        if payload != last:
                            last = payload
                            yield sse(last["status"], last)
                        if last["status"] in TERMINAL:
                            return
                        continue
                    current = fetch_job(app.state.db, job_id)
                    if current is None:
                        return
                    snap = job_snapshot(current)
                    if snap != last:
                        last = snap
                        yield sse(last["status"], last)
                    if last["status"] in TERMINAL:
                        return
            finally:
                if pubsub is not None:
                    pubsub.close()
                if redis is not None:
                    redis.close()

        return StreamingResponse(generate(), media_type="text/event-stream")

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


app = create_app(_media_root(), _database_url(), _redis_url())
