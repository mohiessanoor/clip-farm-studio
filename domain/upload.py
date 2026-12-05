"""One attempt to post one clip. The job does not read this record."""

'''Explicit business events
Harder to create illegal states. State transition functions

or:

Named domain operations.

Easy-to-read code
Easy-to-read tests'''

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class UploadError(Exception):
    """The upload would be illegal, or the session is missing."""


class Platform(Enum):
    YOUTUBE = "youtube"
    INSTAGRAM = "instagram"
    TIKTOK = "tiktok"


class UploadStatus(Enum):
    UPLOADING = "uploading"
    UPLOADED = "uploaded"
    FAILED = "failed"


@dataclass(frozen=True)
class Upload:
    job_id: str
    clip_id: str
    platform: Platform
    status: UploadStatus
    error: str | None
    public_url: str | None

    def __post_init__(self) -> None:
        if self.status is UploadStatus.FAILED and (self.error is None or not self.error.strip()):
            raise UploadError("FAILED without error")
        if self.status is not UploadStatus.FAILED and self.error is not None:
            raise UploadError("error on an upload that has not failed")


def request_upload(
    current: Upload | None,
    job_id: str,
    clip_id: str,
    platform: Platform,
) -> Upload:
    if current is not None and current.status is UploadStatus.UPLOADING:
        raise UploadError("upload is already uploading")
    if current is not None and current.status is UploadStatus.UPLOADED:
        raise UploadError("upload already posted")
    return Upload(
        job_id=job_id,
        clip_id=clip_id,
        platform=platform,
        status=UploadStatus.UPLOADING,
        error=None,
        public_url=None,
    )


def upload_failed(upload: Upload, message: str) -> Upload:
    if upload.status is not UploadStatus.UPLOADING:
        raise UploadError("upload is not uploading")
    text = message.strip()
    if not text:
        raise UploadError("FAILED without error")
    return Upload(
        job_id=upload.job_id,
        clip_id=upload.clip_id,
        platform=upload.platform,
        status=UploadStatus.FAILED,
        error=text,
        public_url=None,
    )


def upload_posted(upload: Upload, public_url: str | None) -> Upload:
    if upload.status is not UploadStatus.UPLOADING:
        raise UploadError("upload is not uploading")
    return Upload(
        job_id=upload.job_id,
        clip_id=upload.clip_id,
        platform=upload.platform,
        status=UploadStatus.UPLOADED,
        error=None,
        public_url=public_url,
    )


def require_session(platform: Platform, directory: Path) -> Path:
    path = directory / f"{platform.value}.json"
    if not path.is_file():
        raise UploadError(f"{platform.value} session is missing")
    return path


def auto_upload_enabled() -> bool:
    return os.environ.get("AUTO_UPLOAD", "").strip().lower() == "true"


def upload_snapshot(upload: Upload) -> dict[str, object]:
    return {
        "platform": upload.platform.value,
        "status": upload.status.value,
        "error": upload.error,
        "public_url": upload.public_url,
    }
