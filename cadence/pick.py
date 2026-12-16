"""Choose one clip on MEDIA_ROOT that may POST the existing upload door."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from domain.upload import Platform, Upload, UploadStatus
from listing import require_listing


@dataclass(frozen=True)
class ClipCandidate:
    job_id: str
    clip_id: str
    path: Path


@dataclass(frozen=True)
class Pick:
    job_id: str
    clip_id: str
    platform: Platform
    path: Path


def pick_next(
    candidates: Sequence[ClipCandidate],
    uploads: Sequence[Upload],
    *,
    platform: Platform,
    media_root: Path,
    posted_today: int,
    daily_cap: int,
) -> Pick | None:
    if daily_cap <= 0 or posted_today < 0 or posted_today >= daily_cap:
        return None
    root = media_root.resolve()
    for candidate in candidates:
        if not _eligible(candidate, uploads, platform=platform, media_root=root):
            continue
        return Pick(
            job_id=candidate.job_id,
            clip_id=candidate.clip_id,
            platform=platform,
            path=candidate.path,
        )
    return None


def _eligible(
    candidate: ClipCandidate,
    uploads: Sequence[Upload],
    *,
    platform: Platform,
    media_root: Path,
) -> bool:
    mp4 = candidate.path
    if not _under_media_root(mp4, media_root):
        return False
    if not mp4.is_file():
        return False
    try:
        require_listing(mp4)
    except FileNotFoundError:
        return False
    status = _status_for(uploads, candidate.job_id, candidate.clip_id, platform)
    if status is UploadStatus.UPLOADED or status is UploadStatus.UPLOADING:
        return False
    return True


def _under_media_root(mp4: Path, media_root: Path) -> bool:
    try:
        mp4.resolve().relative_to(media_root)
    except ValueError:
        return False
    return True


def _status_for(
    uploads: Sequence[Upload],
    job_id: str,
    clip_id: str,
    platform: Platform,
) -> UploadStatus | None:
    for upload in uploads:
        if (
            upload.job_id == job_id
            and upload.clip_id == clip_id
            and upload.platform is platform
        ):
            return upload.status
    return None
