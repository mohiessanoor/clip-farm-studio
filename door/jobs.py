"""Mint a job and stream its row. The till does not cook."""

import json
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from redis import Redis
from redis.exceptions import RedisError

from domain.job import job_new, job_snapshot
from domain.source import SourceError, path_source, url_source
from ledger import admit_job, delete_pending_job, fetch_job
from rail import job_events_channel, run

from door.api import (
    JOB_TIMEOUT_SECONDS,
    TERMINAL,
    WAITING_LIMIT,
    JobRequest,
    PathRequest,
    db_connection,
    sse,
)


def mount_jobs(app: FastAPI, media_root: Path) -> None:

    @app.post("/jobs")
    def create_job(body: JobRequest):
        try:
            if isinstance(body, PathRequest):
                source = path_source(Path(body.path), media_root)
            else:
                source = url_source(body.url)
        except SourceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        job = job_new(uuid.uuid4().hex, source)
        with db_connection(app) as conn:
            admitted = admit_job(conn, job, WAITING_LIMIT)
        if not admitted:
            raise HTTPException(status_code=429, detail="too many jobs waiting")
        if app.state.queue is not None:
            try:
                app.state.queue.enqueue(run, job.id, job_timeout=JOB_TIMEOUT_SECONDS)
            except RedisError as exc:
                with db_connection(app) as conn:
                    delete_pending_job(conn, job.id)
                raise HTTPException(status_code=503, detail="rail unreachable") from exc
        return {"id": job.id}


    @app.get("/jobs/{job_id}")
    def get_job(job_id: str):
        with db_connection(app) as conn:
            job = fetch_job(conn, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job_snapshot(job)

    @app.get("/jobs/{job_id}/events")
    def job_events(job_id: str):
        with db_connection(app) as conn:
            job = fetch_job(conn, job_id)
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
                with db_connection(app) as conn:
                    current = fetch_job(conn, job_id)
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
                    with db_connection(app) as conn:
                        current = fetch_job(conn, job_id)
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

