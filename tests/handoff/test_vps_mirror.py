"""VPS ledger mirror and media-root mapping."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.clip import Clip
from domain.job import CurrentStep, Job, JobStatus
from domain.source import UrlSource
from handoff.vps_mirror import media_root_from_remote, remap_job_to_media_root


def test_media_root_from_remote_strips_host() -> None:
    root = media_root_from_remote("racknerd:/var/lib/clipfarm/misc/clips/")
    assert root.as_posix() == "/var/lib/clipfarm/misc/clips"


def test_remap_job_uses_tray_folder_name() -> None:
    job = Job(
        id="abc" * 10 + "def0",
        source=UrlSource(url="https://example.com/v"),
        status=JobStatus.COMPLETED,
        current_step=CurrentStep.RENDER,
        clips=(
            Clip(
                start=0.0,
                end=60.0,
                text="line",
                path=Path("C:/out/render_show_abc/clip_0.mp4"),
            ),
        ),
        error=None,
    )
    media = Path("/var/lib/clipfarm/misc/clips")
    remapped = remap_job_to_media_root(job, media)
    assert remapped.clips[0].path.as_posix() == (
        "/var/lib/clipfarm/misc/clips/render_show_abc/clip_0.mp4"
    )


def test_mirror_skips_when_vps_url_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    from handoff import vps_mirror

    monkeypatch.delenv(vps_mirror.VPS_DATABASE_ENV, raising=False)
    assert (
        vps_mirror.mirror_synced_jobs(
            laptop_url="postgresql://laptop/db",
            vps_url="",
            job_ids=["job-1"],
            media_root=Path("/media"),
        )
        == 0
    )