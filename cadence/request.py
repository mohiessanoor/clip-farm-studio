"""POST one picked clip through the existing till upload door."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from cadence.pick import Pick
from domain.upload import Platform, Upload, UploadError, UploadStatus


class CadenceRequestError(Exception):
    """The till refused the upload request, or the door could not be reached."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class RequestResult:
    ok: bool
    status_code: int
    job_id: str
    clip_id: str
    platform: Platform
    upload_status: str | None


def fetch_job_uploads(
    job_id: str,
    *,
    base_url: str,
    client: httpx.Client,
) -> tuple[Upload, ...]:
    url = f"{base_url.rstrip('/')}/jobs/{job_id}/uploads"
    try:
        response = client.get(url)
    except httpx.RequestError as exc:
        raise CadenceRequestError(str(exc), status_code=None) from exc
    if response.status_code == 404:
        return ()
    if not (200 <= response.status_code < 300):
        raise CadenceRequestError(
            f"HTTP {response.status_code}: {_error_detail(response)}",
            status_code=response.status_code,
        )
    payload = _json_object(response)
    raw_rows = payload.get("uploads")
    if not isinstance(raw_rows, list):
        return ()
    uploads: list[Upload] = []
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        platform_raw = row.get("platform")
        status_raw = row.get("status")
        clip_id = row.get("clip_id")
        row_job = row.get("job_id") or job_id
        if not isinstance(platform_raw, str) or not isinstance(status_raw, str):
            continue
        if clip_id is None:
            continue
        error = row.get("error")
        public_url = row.get("public_url")
        try:
            uploads.append(
                Upload(
                    job_id=str(row_job),
                    clip_id=str(clip_id),
                    platform=Platform(platform_raw),
                    status=UploadStatus(status_raw),
                    error=str(error) if error is not None else None,
                    public_url=str(public_url) if public_url is not None else None,
                )
            )
        except (UploadError, ValueError):
            continue
    return tuple(uploads)


def posted_count(uploads: tuple[Upload, ...] | list[Upload], platform: Platform) -> int:
    return sum(
        1
        for upload in uploads
        if upload.platform is platform
        and upload.status in {UploadStatus.UPLOADED, UploadStatus.UPLOADING}
    )


def post_upload(
    pick: Pick,
    *,
    base_url: str,
    client: httpx.Client,
) -> RequestResult:
    url = f"{base_url.rstrip('/')}/jobs/{pick.job_id}/clips/{pick.clip_id}/upload"
    try:
        response = client.post(url, json={"platform": pick.platform.value})
    except httpx.RequestError as exc:
        raise CadenceRequestError(str(exc), status_code=None) from exc

    if 200 <= response.status_code < 300:
        body = _json_object(response)
        status = body.get("status")
        return RequestResult(
            ok=True,
            status_code=response.status_code,
            job_id=pick.job_id,
            clip_id=pick.clip_id,
            platform=pick.platform,
            upload_status=str(status) if status is not None else None,
        )

    raise CadenceRequestError(
        f"HTTP {response.status_code}: {_error_detail(response)}",
        status_code=response.status_code,
    )


def _json_object(response: httpx.Response) -> dict[str, object]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    if isinstance(payload, dict):
        return payload
    return {}


def _error_detail(response: httpx.Response) -> str:
    payload = _json_object(response)
    detail = payload.get("detail")
    if detail is not None:
        return str(detail)
    text = response.text.strip()
    return text or response.reason_phrase
