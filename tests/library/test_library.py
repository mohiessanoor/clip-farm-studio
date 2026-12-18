"""Library door: placement copies and the review sweep."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from domain.library import (
    is_successful_library_path,
    is_unsuccessful_library_path,
    sweep_expired_unsuccessful,
    unsuccessful_clips_dir,
)
from domain.shelf import ScoredClip, arrange_shelf
from library.place import place_shelf


def _mp4(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.mp4"
    path.write_bytes(b"x")
    return path


def test_path_guards_resolve_dotdot_and_case(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    (root / "clips" / "unsuccessful").mkdir(parents=True)
    (root / "clips" / "successful").mkdir(parents=True)
    assert is_unsuccessful_library_path(root / "clips" / "Unsuccessful" / "a.mp4")
    assert is_unsuccessful_library_path(root / "clips" / "successful" / ".." / "unsuccessful" / "a.mp4")
    assert not is_unsuccessful_library_path(root / "clips" / "successful" / "a.mp4")
    assert is_successful_library_path(root / "clips" / "successful" / "a.mp4")


def test_place_shelf_copies_publish_and_remove_and_leaves_carry(tmp_path: Path) -> None:
    trays = tmp_path / "out"
    clips = [
        ScoredClip(str(_mp4(trays / f"render_{i}", f"c{i}")), score=float(i), stream=f"s{i}")
        for i in range(12)
    ]
    shelf = arrange_shelf(clips)
    assert shelf.carry and shelf.remove
    root = tmp_path / "lib"
    placed = place_shelf(shelf, root)
    assert len(placed.successful) == 5
    assert all(p.is_file() and is_successful_library_path(p) for p in placed.successful)
    assert len(placed.unsuccessful) == len(shelf.remove)
    assert all(is_unsuccessful_library_path(p) for p in placed.unsuccessful)
    assert all(Path(c.path).is_file() for c in clips)  # copies, not moves
    carried = {Path(c.path).stem for c in shelf.carry}
    placed_stems = {p.stem for p in placed.successful + placed.unsuccessful}
    assert not carried & placed_stems


def test_place_shelf_reports_missing_sources(tmp_path: Path) -> None:
    shelf = arrange_shelf([ScoredClip(str(tmp_path / "gone.mp4"), 1.0, stream="s")])
    placed = place_shelf(shelf, tmp_path / "lib")
    assert placed.missing == (str(tmp_path / "gone.mp4"),)


def test_sweep_deletes_only_expired_entries(tmp_path: Path) -> None:
    root = tmp_path / "lib"
    now = datetime(2026, 1, 10, tzinfo=timezone.utc)
    old = unsuccessful_clips_dir(root) / "old"
    fresh = unsuccessful_clips_dir(root) / "fresh"
    _mp4(old, "old")
    _mp4(fresh, "fresh")
    stale = (now - timedelta(days=4)).timestamp()
    os.utime(old, (stale, stale))
    recent = (now - timedelta(days=1)).timestamp()
    os.utime(fresh, (recent, recent))
    removed = sweep_expired_unsuccessful(root, now=now)
    assert removed == (old,)
    assert not old.exists() and fresh.exists()


def test_sweep_without_folder_is_quiet(tmp_path: Path) -> None:
    assert sweep_expired_unsuccessful(tmp_path / "none", now=datetime.now(timezone.utc)) == ()
