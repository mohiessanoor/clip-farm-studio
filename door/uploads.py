"""Ask the rail to post one clip. The till does not open a browser."""

from fastapi import FastAPI, HTTPException
from redis.exceptions import RedisError

from domain.upload import Platform, UploadError, request_upload, upload_snapshot
from ledger import delete_upload, fetch_job, fetch_upload, fetch_uploads_for_job, save_upload
from rail import upload_run

from door.api import JOB_TIMEOUT_SECONDS, UploadRequest, db_connection


def mount_uploads(app: FastAPI) -> None:
    @app.get("/jobs/{job_id}/uploads")
    def list_uploads(job_id: str):
        with db_connection(app) as conn:
            job = fetch_job(conn, job_id)
            if job is None:
                raise HTTPException(status_code=404, detail="job not found")
            rows = fetch_uploads_for_job(conn, job_id)
        return {
            "uploads": [
                {
                    **upload_snapshot(upload),
                    "job_id": upload.job_id,
                    "clip_id": upload.clip_id,
                }
                for upload in rows
            ]
        }

    @app.post("/jobs/{job_id}/clips/{clip_id}/upload")
    def create_upload(job_id: str, clip_id: str, body: UploadRequest):
        with db_connection(app) as conn:
            job = fetch_job(conn, job_id)
            if job is None or not clip_id.isdigit() or int(clip_id) >= len(job.clips):
                raise HTTPException(status_code=404, detail="clip not found")
            clip = job.clips[int(clip_id)]
            if not clip.path.is_file():
                raise HTTPException(status_code=400, detail="clip file is missing")
            platform = Platform(body.platform)
            current = fetch_upload(conn, job_id, clip_id, platform.value)
            try:
                upload = request_upload(current, job_id, clip_id, platform)
            except UploadError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            save_upload(conn, upload)
        if app.state.upload_queue is not None:
            try:
                app.state.upload_queue.enqueue(
                    upload_run,
                    job_id,
                    clip_id,
                    platform.value,
                    job_timeout=JOB_TIMEOUT_SECONDS,
                )
            except RedisError as exc:
                with db_connection(app) as conn:
                    if current is None:
                        delete_upload(conn, job_id, clip_id, platform.value)
                    else:
                        save_upload(conn, current)
                raise HTTPException(status_code=503, detail="rail unreachable") from exc
        return upload_snapshot(upload)

