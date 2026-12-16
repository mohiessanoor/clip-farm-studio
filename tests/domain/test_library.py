"""Laptop library layout under clip farm videos."""

from pathlib import Path

from domain.library import (
    REVIEW_DAYS,
    library_root,
    source_videos_dir,
    successful_clips_dir,
    unsuccessful_clips_dir,
)


def test_review_hold_is_three_days() -> None:
    assert REVIEW_DAYS == 3


def test_library_paths_nest_under_the_root(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "clip farm videos"
    monkeypatch.setenv("CLIP_FARM_VIDEOS_DIR", str(root))
    assert library_root() == root
    assert source_videos_dir() == root / "source videos"
    assert successful_clips_dir() == root / "clips" / "successful"
    assert unsuccessful_clips_dir() == root / "clips" / "unsuccessful"
