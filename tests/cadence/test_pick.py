"""Stage 6.5 milestone 1: pick one eligible clip on MEDIA_ROOT for a platform."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.upload import Platform, Upload, UploadStatus
from listing import build_listing, write_listing


def _load_pick_api():
    from cadence import pick

    return pick


def _make_vps_clip(
    media_root: Path,
    name: str,
    *,
    with_mp4: bool = True,
    with_listing: bool = True,
) -> Path:
    clip_dir = media_root / name
    clip_dir.mkdir(parents=True, exist_ok=True)
    mp4 = clip_dir / f"{name}.mp4"
    if with_mp4:
        mp4.write_bytes(f"mp4-bytes-{name}".encode("utf-8"))
    if with_listing:
        item = build_listing(
            f"Spoken highlight passage for {name}.",
            reason=f"Key moment in {name}",
            channel="gaming",
        )
        write_listing(mp4, item)
    return mp4


def test_pick_next_selects_clip_with_mp4_and_listing_not_yet_uploaded(tmp_path: Path) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    mp4 = _make_vps_clip(media_root, "clip_00")

    candidate = pick.ClipCandidate(job_id="job-1", clip_id="0", path=mp4)
    chosen = pick.pick_next(
        [candidate],
        [],
        platform=Platform.YOUTUBE,
        media_root=media_root,
        posted_today=0,
        daily_cap=5,
    )

    assert chosen is not None
    assert chosen.job_id == "job-1"
    assert chosen.clip_id == "0"
    assert chosen.platform is Platform.YOUTUBE


def test_pick_next_skips_clip_when_listing_json_is_missing(tmp_path: Path) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    unlisted = _make_vps_clip(media_root, "clip_unlisted", with_mp4=True, with_listing=False)
    listed = _make_vps_clip(media_root, "clip_listed", with_mp4=True, with_listing=True)

    candidates = [
        pick.ClipCandidate(job_id="job-bad", clip_id="0", path=unlisted),
        pick.ClipCandidate(job_id="job-good", clip_id="1", path=listed),
    ]
    chosen = pick.pick_next(
        candidates,
        [],
        platform=Platform.YOUTUBE,
        media_root=media_root,
        posted_today=0,
        daily_cap=5,
    )

    assert chosen is not None
    assert chosen.job_id == "job-good"
    assert chosen.clip_id == "1"

    # When only an unlisted clip exists, nothing is picked.
    assert (
        pick.pick_next(
            [candidates[0]],
            [],
            platform=Platform.YOUTUBE,
            media_root=media_root,
            posted_today=0,
            daily_cap=5,
        )
        is None
    )


def test_pick_next_skips_clip_when_mp4_is_missing(tmp_path: Path) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    ghost = _make_vps_clip(media_root, "clip_ghost", with_mp4=False, with_listing=True)
    real = _make_vps_clip(media_root, "clip_real", with_mp4=True, with_listing=True)

    candidates = [
        pick.ClipCandidate(job_id="job-ghost", clip_id="0", path=ghost),
        pick.ClipCandidate(job_id="job-real", clip_id="0", path=real),
    ]
    chosen = pick.pick_next(
        candidates,
        [],
        platform=Platform.INSTAGRAM,
        media_root=media_root,
        posted_today=0,
        daily_cap=5,
    )

    assert chosen is not None
    assert chosen.job_id == "job-real"

    assert (
        pick.pick_next(
            [candidates[0]],
            [],
            platform=Platform.INSTAGRAM,
            media_root=media_root,
            posted_today=0,
            daily_cap=5,
        )
        is None
    )


def test_pick_next_skips_clip_outside_media_root(tmp_path: Path) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    media_root.mkdir()
    outside = _make_vps_clip(tmp_path / "elsewhere", "clip_outside")

    candidate = pick.ClipCandidate(job_id="job-out", clip_id="0", path=outside)
    chosen = pick.pick_next(
        [candidate],
        [],
        platform=Platform.TIKTOK,
        media_root=media_root,
        posted_today=0,
        daily_cap=5,
    )

    assert chosen is None


def test_pick_next_skips_uploaded_and_uploading_but_allows_failed_retry(tmp_path: Path) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    mp4_done = _make_vps_clip(media_root, "clip_done")
    mp4_busy = _make_vps_clip(media_root, "clip_busy")
    mp4_retry = _make_vps_clip(media_root, "clip_retry")

    candidates = [
        pick.ClipCandidate(job_id="job-done", clip_id="0", path=mp4_done),
        pick.ClipCandidate(job_id="job-busy", clip_id="0", path=mp4_busy),
        pick.ClipCandidate(job_id="job-retry", clip_id="0", path=mp4_retry),
    ]
    uploads = [
        Upload(
            job_id="job-done",
            clip_id="0",
            platform=Platform.YOUTUBE,
            status=UploadStatus.UPLOADED,
            error=None,
            public_url="https://youtu.be/abc",
        ),
        Upload(
            job_id="job-busy",
            clip_id="0",
            platform=Platform.YOUTUBE,
            status=UploadStatus.UPLOADING,
            error=None,
            public_url=None,
        ),
        Upload(
            job_id="job-retry",
            clip_id="0",
            platform=Platform.YOUTUBE,
            status=UploadStatus.FAILED,
            error="transient 503",
            public_url=None,
        ),
    ]

    chosen = pick.pick_next(
        candidates,
        uploads,
        platform=Platform.YOUTUBE,
        media_root=media_root,
        posted_today=1,
        daily_cap=5,
    )

    assert chosen is not None
    assert chosen.job_id == "job-retry"
    assert chosen.clip_id == "0"


def test_pick_next_only_checks_uploaded_status_for_requested_platform(tmp_path: Path) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    mp4 = _make_vps_clip(media_root, "clip_00")

    candidate = pick.ClipCandidate(job_id="job-1", clip_id="0", path=mp4)
    # Already posted to Instagram, still eligible for TikTok.
    uploads = [
        Upload(
            job_id="job-1",
            clip_id="0",
            platform=Platform.INSTAGRAM,
            status=UploadStatus.UPLOADED,
            error=None,
            public_url="https://instagram.com/reel/abc",
        ),
    ]

    chosen = pick.pick_next(
        [candidate],
        uploads,
        platform=Platform.TIKTOK,
        media_root=media_root,
        posted_today=0,
        daily_cap=5,
    )

    assert chosen is not None
    assert chosen.job_id == "job-1"
    assert chosen.platform is Platform.TIKTOK


@pytest.mark.parametrize(
    ("posted_today", "daily_cap"),
    [
        (5, 5),
        (6, 5),
        (3, 3),
        (0, 0),
    ],
)
def test_pick_next_honours_daily_cap_from_caller(
    tmp_path: Path, posted_today: int, daily_cap: int
) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    mp4 = _make_vps_clip(media_root, "clip_00")

    candidate = pick.ClipCandidate(job_id="job-1", clip_id="0", path=mp4)
    chosen = pick.pick_next(
        [candidate],
        [],
        platform=Platform.YOUTUBE,
        media_root=media_root,
        posted_today=posted_today,
        daily_cap=daily_cap,
    )

    assert chosen is None


def test_pick_next_returns_at_most_one_candidate_per_call(tmp_path: Path) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    candidates = [
        pick.ClipCandidate(
            job_id=f"job-{i}",
            clip_id="0",
            path=_make_vps_clip(media_root, f"clip_{i:02d}"),
        )
        for i in range(5)
    ]

    chosen = pick.pick_next(
        candidates,
        [],
        platform=Platform.YOUTUBE,
        media_root=media_root,
        posted_today=0,
        daily_cap=5,
    )

    assert chosen is not None
    assert not isinstance(chosen, (list, tuple, set))
    assert chosen.job_id == "job-0"
    assert chosen.clip_id == "0"


@pytest.mark.parametrize(
    ("posted_today", "daily_cap"),
    [(-1, 0), (-1, 5), (0, 0), (0, -1), (3, -2)],
)
def test_pick_next_returns_none_when_daily_cap_not_positive_or_posted_today_negative(
    tmp_path: Path, posted_today: int, daily_cap: int
) -> None:
    pick = _load_pick_api()
    media_root = tmp_path / "media"
    mp4 = _make_vps_clip(media_root, "clip_00")
    candidate = pick.ClipCandidate(job_id="job-1", clip_id="0", path=mp4)

    chosen = pick.pick_next(
        [candidate],
        [],
        platform=Platform.YOUTUBE,
        media_root=media_root,
        posted_today=posted_today,
        daily_cap=daily_cap,
    )

    assert chosen is None
