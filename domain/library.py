"""Laptop library for source media and scored clips under ``clip farm videos``.

Successful clips wait here until every platform upload record is ``uploaded``.
Unsuccessful (discarded) clips stay for review for ``REVIEW_DAYS``, laptop only,
then are deleted from disk. They are never synced to RackNerd.
"""

from pathlib import Path

REVIEW_DAYS = 3
_DEFAULT_ROOT_NAME = "clip farm videos"


def library_root(home: Path | None = None) -> Path:
    """``~/clip farm videos`` unless ``CLIP_FARM_VIDEOS_DIR`` names another tree."""
    import os

    named = (os.environ.get("CLIP_FARM_VIDEOS_DIR") or "").strip()
    if named:
        return Path(named)
    base = home if home is not None else Path.home()
    return base / _DEFAULT_ROOT_NAME


def source_videos_dir(root: Path | None = None) -> Path:
    return (root or library_root()) / "source videos"


def successful_clips_dir(root: Path | None = None) -> Path:
    return (root or library_root()) / "clips" / "successful"


def unsuccessful_clips_dir(root: Path | None = None) -> Path:
    return (root or library_root()) / "clips" / "unsuccessful"
