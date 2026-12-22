"""Mirror completed jobs onto the VPS ledger with clip paths on MEDIA_ROOT."""

from __future__ import annotations

import logging
import os
import subprocess
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path, PurePosixPath

import psycopg
from psycopg.rows import dict_row

from domain.clip import Clip
from domain.job import Job, JobStatus
from ledger import fetch_job, insert_job, save_job
from ledger.jobs import ensure_schema

log = logging.getLogger(__name__)

VPS_DATABASE_ENV = "CLIP_FARM_VPS_DATABASE_URL"
SYNC_MEDIA_ROOT_ENV = "CLIP_FARM_SYNC_MEDIA_ROOT"
CADENCE_AFTER_SYNC_ENV = "CLIP_FARM_CADENCE_AFTER_SYNC"
CADENCE_SSH_HOST_ENV = "CLIP_FARM_CADENCE_SSH_HOST"
CADENCE_BASE_URL_ENV = "CLIP_FARM_CADENCE_BASE_URL"
CADENCE_MEDIA_ROOT_ENV = "CLIP_FARM_CADENCE_MEDIA_ROOT"
DEFAULT_CADENCE_PLATFORMS = ("youtube", "instagram", "tiktok")


def media_root_from_remote(remote: str) -> Path:
    """Turn ``host:/var/lib/.../clips/`` into a POSIX media root for clip paths."""
    _, _, path = remote.partition(":")
    if not path:
        raise ValueError(f"sync remote has no path: {remote}")
    normalized = PurePosixPath(path.strip().rstrip("/"))
    return Path(normalized.as_posix())


def remap_job_to_media_root(job: Job, media_root: Path) -> Job:
    """Same job row; each clip path becomes ``<media_root>/<tray>/<file>``."""
    clips: list[Clip] = []
    for clip in job.clips:
        tray = clip.path.parent.name
        target = media_root / tray / clip.path.name
        clips.append(replace(clip, path=target))
    return replace(job, clips=tuple(clips))


def mirror_synced_jobs(
    *,
    laptop_url: str,
    vps_url: str | None,
    job_ids: Sequence[str],
    media_root: Path,
) -> int:
    """Upsert COMPLETED jobs on the VPS book with remapped clip paths."""
    url = (vps_url if vps_url is not None else os.environ.get(VPS_DATABASE_ENV, "")).strip()
    if not url:
        log.warning("handoff: %s is not set; skipping VPS ledger mirror", VPS_DATABASE_ENV)
        return 0
    unique = sorted({job_id.strip() for job_id in job_ids if job_id.strip()})
    if not unique:
        return 0
    mirrored = 0
    with psycopg.connect(laptop_url, row_factory=dict_row) as laptop_conn, psycopg.connect(
        url, row_factory=dict_row
    ) as vps_conn:
        ensure_schema(vps_conn)
        for job_id in unique:
            job = fetch_job(laptop_conn, job_id)
            if job is None or job.status is not JobStatus.COMPLETED or not job.clips:
                continue
            on_vps = remap_job_to_media_root(job, media_root)
            if fetch_job(vps_conn, job_id) is None:
                insert_job(vps_conn, on_vps)
            else:
                save_job(vps_conn, on_vps)
            mirrored += 1
            log.info("handoff: mirrored job %s to VPS (%d clip paths)", job_id, len(on_vps.clips))
    return mirrored


def maybe_run_cadence_ticks(
    *,
    ssh_host: str | None = None,
    base_url: str | None = None,
    media_root: Path | None = None,
    platforms: Sequence[str] = DEFAULT_CADENCE_PLATFORMS,
) -> list[str]:
    """SSH to the VPS and run one ``cadence once`` per platform (optional)."""
    enabled = os.environ.get(CADENCE_AFTER_SYNC_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
    if not enabled:
        return []
    host = (ssh_host if ssh_host is not None else os.environ.get(CADENCE_SSH_HOST_ENV, "racknerd")).strip()
    till = (
        base_url if base_url is not None else os.environ.get(CADENCE_BASE_URL_ENV, "").strip()
    )
    root = media_root
    if root is None:
        named = os.environ.get(CADENCE_MEDIA_ROOT_ENV, "").strip()
        root = Path(named) if named else None
    if not host or not till or root is None:
        return [f"{CADENCE_AFTER_SYNC_ENV}=1 but cadence ssh/url/media_root is incomplete"]
    errors: list[str] = []
    for platform in platforms:
        remote = (
            f"cd /opt/clipfarm/app && /opt/clipfarm/venv/bin/python -m cadence once "
            f"--platform {platform} "
            f"--base-url {till} "
            f"--media-root {root.as_posix()} "
            f"--daily-cap 5"
        )
        try:
            proc = subprocess.run(
                ["ssh", "-o", "BatchMode=yes", host, remote],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"cadence {platform}: {exc}")
            continue
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip() or f"exit {proc.returncode}"
            errors.append(f"cadence {platform}: {detail}")
        else:
            log.info("handoff: cadence once %s on %s ok", platform, host)
    return errors