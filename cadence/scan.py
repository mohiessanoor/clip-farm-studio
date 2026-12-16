"""Find listed mp4s on MEDIA_ROOT and recover job_id / clip_id from the tray path."""

from __future__ import annotations

import re
from pathlib import Path

from cadence.pick import ClipCandidate
from listing import require_listing

_CLIP_FILE = re.compile(r"^clip_(\d+)\.mp4$", re.IGNORECASE)
_JOB_HEX = re.compile(r"([0-9a-f]{32})$", re.IGNORECASE)


def scan_candidates(media_root: Path) -> list[ClipCandidate]:
    root = media_root.resolve()
    if not root.is_dir():
        return []
    found: list[ClipCandidate] = []
    for mp4 in sorted(root.rglob("*.mp4")):
        candidate = _candidate_from_mp4(mp4, root)
        if candidate is not None:
            found.append(candidate)
    return found


def _candidate_from_mp4(mp4: Path, media_root: Path) -> ClipCandidate | None:
    name_match = _CLIP_FILE.match(mp4.name)
    if name_match is None:
        return None
    job_id = _job_id_from_path(mp4, media_root)
    if job_id is None:
        return None
    try:
        mp4.resolve().relative_to(media_root)
    except ValueError:
        return None
    try:
        require_listing(mp4)
    except FileNotFoundError:
        return None
    return ClipCandidate(
        job_id=job_id,
        clip_id=str(int(name_match.group(1))),
        path=mp4,
    )


def _job_id_from_path(mp4: Path, media_root: Path) -> str | None:
    root = media_root.resolve()
    current = mp4.resolve().parent
    while True:
        found = _job_id_from_folder(current.name)
        if found is not None:
            return found
        if current == root or current.parent == current:
            return None
        current = current.parent


def _job_id_from_folder(folder: str) -> str | None:
    match = _JOB_HEX.search(folder.replace("-", ""))
    if match is None:
        return None
    return match.group(1).casefold()
