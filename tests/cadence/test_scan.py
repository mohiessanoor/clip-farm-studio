"""Scan MEDIA_ROOT for listed clip_NNN.mp4 trays."""

from __future__ import annotations

from pathlib import Path

from cadence.scan import scan_candidates
from listing import build_listing, write_listing


def _tray(media_root: Path, job_id: str, index: int, *, listing: bool = True) -> Path:
    folder = media_root / f"render_show_{job_id}"
    folder.mkdir(parents=True, exist_ok=True)
    mp4 = folder / f"clip_{index:03d}.mp4"
    mp4.write_bytes(b"mp4")
    if listing:
        write_listing(
            mp4,
            build_listing("Spoken highlight passage.", reason="Key moment", channel="crypto"),
        )
    return mp4


def test_scan_candidates_reads_job_hex_and_clip_index(tmp_path: Path) -> None:
    job_id = "a" * 32
    _tray(tmp_path, job_id, 0)
    _tray(tmp_path, job_id, 2)
    found = scan_candidates(tmp_path)
    assert [(c.job_id, c.clip_id) for c in found] == [(job_id, "0"), (job_id, "2")]


def test_scan_candidates_reads_job_hex_from_cook_clips_subdir(tmp_path: Path) -> None:
    job_id = "c" * 32
    folder = tmp_path / f"render_vertical_slice_src_{job_id}" / "clips"
    folder.mkdir(parents=True)
    mp4 = folder / "clip_000.mp4"
    mp4.write_bytes(b"mp4")
    write_listing(
        mp4,
        build_listing("Spoken highlight passage.", reason="Key moment", channel="crypto"),
    )
    found = scan_candidates(tmp_path)
    assert [(c.job_id, c.clip_id) for c in found] == [(job_id, "0")]


def test_scan_candidates_skips_unlisted_or_unparseable(tmp_path: Path) -> None:
    job_id = "b" * 32
    _tray(tmp_path, job_id, 0, listing=False)
    stray = tmp_path / "not-a-tray"
    stray.mkdir()
    (stray / "highlight.mp4").write_bytes(b"mp4")
    assert scan_candidates(tmp_path) == []
