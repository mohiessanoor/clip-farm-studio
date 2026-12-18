"""Laptop library for source media and scored clips under ``clip farm videos``.

Successful clips wait here until every platform upload record is ``uploaded``.
Unsuccessful (discarded) clips stay for review for ``REVIEW_DAYS``, laptop only,
then are deleted from disk. They are never synced to RackNerd.
"""

import shutil
from datetime import datetime, timedelta
from pathlib import Path

REVIEW_DAYS = 3
_UNSUCCESSFUL_MARKER = ("clips", "unsuccessful")
_SUCCESSFUL_MARKER = ("clips", "successful")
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


def is_unsuccessful_library_path(path: Path) -> bool:
    """True when ``path`` sits under ``clips/unsuccessful``."""
    return _has_marker(path, _UNSUCCESSFUL_MARKER)


def is_successful_library_path(path: Path) -> bool:
    """True when ``path`` sits under ``clips/successful``."""
    return _has_marker(path, _SUCCESSFUL_MARKER)


def _has_marker(path: Path, marker: tuple[str, str]) -> bool:
    # Resolve first so "../unsuccessful" and symlinks cannot hide the folder;
    # casefold because Windows/macOS filesystems are case-insensitive.
    parts = tuple(part.casefold() for part in path.resolve().parts)
    for index in range(len(parts) - 1):
        if parts[index : index + 2] == marker:
            return True
    return False


def sweep_expired_unsuccessful(
    root: Path | None = None,
    *,
    now: datetime,
    days: int = REVIEW_DAYS,
) -> tuple[Path, ...]:
    """Delete entries under ``unsuccessful/`` whose mtime is older than ``days``.

    Returns the removed paths. A missing folder removes nothing. ``now`` must
    be timezone-aware when the filesystem stamp is read as UTC.
    """
    folder = unsuccessful_clips_dir(root)
    if not folder.is_dir():
        return ()
    cutoff = (now - timedelta(days=days)).timestamp()
    removed: list[Path] = []
    for entry in sorted(folder.iterdir()):
        if entry.stat().st_mtime >= cutoff:
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
        removed.append(entry)
    return tuple(removed)
