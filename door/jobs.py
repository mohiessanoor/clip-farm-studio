"""Mint a job and stream its row. The till does not cook."""

import json
import re
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from redis import Redis

from domain.job import job_new, job_snapshot
from domain.source import SourceError, path_source, url_source
from ledger import fetch_job
from rail import RailUnreachable, file_job, job_events_channel

from door.api import (
    JOB_TIMEOUT_SECONDS,
    TERMINAL,
    WAITING_LIMIT,
    JobRequest,
    PathRequest,
    db_connection,
    sse_html,
)
from ui.openclaw import watch_card_html, watch_stream_html

# Same shape as OpenClaw's job-id door. Unsafe ids never reach the ledger.
_JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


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
        try:
            filed = file_job(
                lambda: db_connection(app),
                app.state.queue,
                job,
                waiting_limit=WAITING_LIMIT,
                job_timeout=JOB_TIMEOUT_SECONDS,
            )
        except RailUnreachable as exc:
            raise HTTPException(status_code=503, detail="rail unreachable") from exc
        if not filed:
            raise HTTPException(status_code=429, detail="too many jobs waiting")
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
                yield _watch_sse(last)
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
                            yield _watch_sse(last)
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
                        yield _watch_sse(last)
                    if last["status"] in TERMINAL:
                        return
            finally:
                if pubsub is not None:
                    pubsub.close()
                if redis is not None:
                    redis.close()

        return StreamingResponse(generate(), media_type="text/event-stream")

    @app.get("/watch/events")
    def watch_events(ids: str = ""):
        """One SSE for a frozen bare-watch board. Per-job /jobs/{id}/events stays separate."""
        job_ids = _board_job_ids(ids)
        with db_connection(app) as conn:
            for job_id in job_ids:
                if fetch_job(conn, job_id) is None:
                    raise HTTPException(status_code=404, detail="job not found")

        def generate():
            # One connection, subscribed to every listed channel. Not one client per job.
            redis = Redis.from_url(app.state.redis_url) if app.state.redis_url else None
            pubsub = None
            try:
                if redis is not None:
                    pubsub = redis.pubsub(ignore_subscribe_messages=True)
                    pubsub.subscribe(*(job_events_channel(job_id) for job_id in job_ids))
                last: dict[str, dict] = {}
                for snap in _board_snapshots(app, job_ids):
                    if snap is None:
                        continue
                    last[str(snap["id"])] = snap
                    yield _board_watch_sse(snap)
                if pubsub is None or _board_all_terminal(last, job_ids):
                    return
                allowed = set(job_ids)
                while True:
                    message = pubsub.get_message(timeout=0.5)
                    if message and message.get("type") == "message":
                        raw = message["data"]
                        if isinstance(raw, bytes):
                            raw = raw.decode()
                        payload = json.loads(raw)
                        job_id = str(payload.get("id", ""))
                        # Membership froze at connect. A later admit is not on this board.
                        if job_id not in allowed:
                            continue
                        if payload != last.get(job_id):
                            last[job_id] = payload
                            yield _board_watch_sse(payload)
                        if _board_all_terminal(last, job_ids):
                            return
                        continue
                    for snap in _board_snapshots(app, job_ids):
                        if snap is None:
                            continue
                        job_id = str(snap["id"])
                        if snap != last.get(job_id):
                            last[job_id] = snap
                            yield _board_watch_sse(snap)
                    if _board_all_terminal(last, job_ids):
                        return
            finally:
                if pubsub is not None:
                    pubsub.close()
                if redis is not None:
                    redis.close()

        return StreamingResponse(generate(), media_type="text/event-stream")


def _board_job_ids(raw: str) -> list[str]:
    parts = [part.strip() for part in (raw or "").split(",")]
    job_ids = [part for part in parts if part]
    if not job_ids:
        raise HTTPException(status_code=400, detail="ids is empty")
    for job_id in job_ids:
        if _JOB_ID_RE.fullmatch(job_id) is None:
            raise HTTPException(status_code=400, detail="job id is blank or unsafe")
    return job_ids


def _board_snapshots(app: FastAPI, job_ids: list[str]) -> list[dict | None]:
    with db_connection(app) as conn:
        found: list[dict | None] = []
        for job_id in job_ids:
            current = fetch_job(conn, job_id)
            found.append(None if current is None else job_snapshot(current))
        return found


def _board_all_terminal(last: dict[str, dict], job_ids: list[str]) -> bool:
    return all(
        job_id in last and last[job_id].get("status") in TERMINAL for job_id in job_ids
    )


def _board_watch_sse(snapshot: dict) -> str:
    return sse_html("message", watch_card_html(str(snapshot["id"]), **_watch_view(snapshot)))


def _watch_sse(snapshot: dict) -> str:
    """HTMX WATCH listens for ``message``; markup matches the first-paint fragment."""
    return sse_html(
        "message",
        watch_stream_html(str(snapshot["id"]), **_watch_view(snapshot)),
    )


def _watch_view(snapshot: dict) -> dict[str, str | None]:
    error = snapshot.get("error")
    step = snapshot.get("current_step")
    return {
        "status": str(snapshot["status"]),
        "current_step": None if step is None else str(step),
        "error": None if error is None else str(error),
    }

