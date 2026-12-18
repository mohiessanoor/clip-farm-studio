"""Copy shelf verdicts onto the laptop library. Files only; no database."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from domain.library import successful_clips_dir, unsuccessful_clips_dir
from domain.shelf import ScoredClip, Shelf


@dataclass(frozen=True)
class Placement:
    successful: tuple[Path, ...]
    unsuccessful: tuple[Path, ...]
    missing: tuple[str, ...]


def place_shelf(shelf: Shelf, root: Path | None = None) -> Placement:
    """Copy publish to ``clips/successful/<stem>/`` and remove to ``clips/unsuccessful/<stem>/``.

    Carry clips are untouched. Source trays are never moved. A source mp4 that
    is gone is reported in ``missing``. Copies get a fresh mtime so the review
    sweep counts from placement, not from the cook.
    """
    missing: list[str] = []
    good = _copy_all(shelf.publish, successful_clips_dir(root), missing)
    bad = _copy_all(shelf.remove, unsuccessful_clips_dir(root), missing)
    return Placement(successful=good, unsuccessful=bad, missing=tuple(missing))


def _copy_all(clips: tuple[ScoredClip, ...], base: Path, missing: list[str]) -> tuple[Path, ...]:
    landed: list[Path] = []
    for clip in clips:
        source = Path(clip.path)
        if not source.is_file():
            missing.append(clip.path)
            continue
        target_dir = base / source.stem
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / source.name
        shutil.copyfile(source, target)
        landed.append(target)
    return tuple(landed)
