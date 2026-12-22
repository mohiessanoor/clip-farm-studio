"""Cook-done handoff: library placement, listings for the publish set, rsync to the VPS.

Reuses the library, listing, and sync doors. It never uploads, never runs
cadence, and never imports ``aigateway``. The rsync remote comes from
``CLIP_FARM_SYNC_REMOTE`` (read here, not in ``sync``).
"""

from __future__ import annotations

import logging
import os
import socket
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import psycopg
from psycopg.rows import dict_row

from domain.job import JobStatus
from domain.library import (
    is_successful_library_path,
    library_root,
    successful_clips_dir,
    sweep_expired_unsuccessful,
)
from domain.shelf import ScoredClip, Shelf, arrange_shelf
from ledger.decisions import fetch_decisions
from ledger.inspect import fetch_jobs_matching
from library.place import place_shelf
from listing.pack import BatchClip, write_batch_listings
from query.shelf import pick_winner
from sync.handoff import SyncError, plan_batch, sync_batch

log = logging.getLogger(__name__)

SYNC_REMOTE_ENV = "CLIP_FARM_SYNC_REMOTE"
_SYNCED_NAME = "handoff-synced.txt"
_UNSET = object()


@dataclass(frozen=True)
class Winner:
    """A job's winning clip with the words its listing is written from."""

    clip: ScoredClip
    text: str
    reason: str | None


@dataclass
class HandoffResult:
    placed: int = 0
    listed: int = 0
    synced: int = 0
    mirrored: int = 0
    errors: list[str] = field(default_factory=list)


def run_once(
    *,
    database_url: str | None = None,
    root: Path | None = None,
    channel: str | None = None,
    remote: str | None = None,
    qwen_client: object = _UNSET,
    runner: Callable[..., object] | None = None,
    load_winners: Callable[[], Sequence[Winner]] | None = None,
    now: datetime | None = None,
) -> HandoffResult:
    """Sweep, place the shelf, list the publish set, and rsync what has a listing.

    A failed step is recorded in ``errors`` and logged; later steps that do not
    depend on it still run. Only the shelf read can raise (no ledger, no shelf).
    """
    library = root if root is not None else library_root()
    result = HandoffResult()
    removed = sweep_expired_unsuccessful(library, now=now or datetime.now(timezone.utc))
    log.info("handoff: swept %d expired unsuccessful clip(s)", len(removed))

    winners = list(load_winners() if load_winners is not None else _ledger_winners(database_url))
    shelf = arrange_shelf([winner.clip for winner in winners])
    done = _read_synced(library)
    publish = tuple(clip for clip in shelf.publish if clip.path not in done)
    placement = place_shelf(Shelf(publish=publish, carry=shelf.carry, remove=shelf.remove), library)
    result.placed = len(placement.successful)
    for path in placement.missing:
        log.warning("handoff: cook output is gone: %s", path)

    landed = _publish_targets(publish, placement.successful, library)
    if not landed:
        log.info("handoff: nothing new to publish")
        return result
    by_path = {winner.clip.path: winner for winner in winners}

    chosen_channel = (channel if channel is not None else os.environ.get("STUDIO_CHANNEL", "")).strip() or "misc"
    qwen = _reachable_qwen() if qwen_client is _UNSET else qwen_client
    batch = [
        BatchClip(mp4_path=target, clip_text=by_path[source].text, reason=by_path[source].reason)
        for source, target in landed
    ]
    try:
        outcome = write_batch_listings(batch, channel=chosen_channel, qwen_client=qwen)
    except Exception as exc:  # a bad channel or write failure must not hide the placement
        _fail(result, f"listing failed: {exc}")
        return result
    result.listed = len(outcome.written)
    listed = [(source, target) for source, target in landed if (target.parent / "listing.json").is_file()]

    destination = (remote if remote is not None else os.environ.get(SYNC_REMOTE_ENV, "")).strip()
    if not destination:
        _fail(result, f"{SYNC_REMOTE_ENV} is not set; skipping sync")
        return result
    targets = [target for _, target in listed if is_successful_library_path(target)]
    if not targets:
        return result
    try:
        batch_plan = plan_batch(targets)
        sync_batch(batch_plan, remote=destination, runner=runner, max_connection_retries=0)
    except (OSError, SyncError, ValueError) as exc:
        _fail(result, f"sync failed: {exc}")
        return result
    result.synced = len(targets)
    synced_sources = [source for source, target in listed if target in targets]
    _remember_synced(library, synced_sources)
    log.info("handoff: synced %d clip(s) to %s", result.synced, destination)

    laptop_url = (database_url if database_url is not None else os.environ.get("DATABASE_URL", "")).strip()
    media_root = _resolve_media_root(destination)
    job_ids = [by_path[source].clip.stream for source in synced_sources if source in by_path]
    if laptop_url:
        from handoff.vps_mirror import mirror_synced_jobs, maybe_run_cadence_ticks

        try:
            result.mirrored = mirror_synced_jobs(
                laptop_url=laptop_url,
                vps_url=None,
                job_ids=job_ids,
                media_root=media_root,
            )
        except Exception as exc:
            _fail(result, f"VPS ledger mirror failed: {exc}")
        for message in maybe_run_cadence_ticks(media_root=media_root):
            _fail(result, message)
    return result


def _fail(result: HandoffResult, message: str) -> None:
    log.error("handoff: %s", message)
    result.errors.append(message)


def _publish_targets(
    publish: Sequence[ScoredClip], placed: Sequence[Path], root: Path
) -> list[tuple[str, Path]]:
    """Pair each publish clip's tray path with the copy ``place_shelf`` made."""
    base = successful_clips_dir(root)
    wanted = set(placed)
    pairs: list[tuple[str, Path]] = []
    for clip in publish:
        source = Path(clip.path)
        target = base / source.stem / source.name
        if target in wanted:
            pairs.append((clip.path, target))
    return pairs


def _ledger_winners(database_url: str | None) -> list[Winner]:
    url = (database_url if database_url is not None else os.environ.get("DATABASE_URL", "")).strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    winners: list[Winner] = []
    with psycopg.connect(url, row_factory=dict_row) as conn:
        for job in fetch_jobs_matching(conn, status=JobStatus.COMPLETED.value):
            if not job.clips:
                continue
            decisions = fetch_decisions(conn, job.id)
            clip, score = pick_winner(job.clips, decisions)
            index = next((i for i, other in enumerate(job.clips) if other is clip), 0)
            reason = decisions[index].reason if index < len(decisions) else ""
            winners.append(
                Winner(
                    clip=ScoredClip(path=str(clip.path), score=score, held=False, stream=job.id),
                    text=clip.text,
                    reason=reason or None,
                )
            )
    return winners


def _reachable_qwen():
    """The local Qwen client when Ollama answers a TCP connect; otherwise None."""
    try:
        from local_qwen import default_client

        client = default_client()
        parsed = urlparse(os.environ.get("LOCAL_QWEN_BASE_URL", "http://127.0.0.1:11434"))
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((parsed.hostname or "127.0.0.1", port), timeout=1.0):
            pass
        return client
    except Exception as exc:
        log.info("handoff: local qwen unavailable (%s); template descriptions", exc)
        return None


def _synced_file(root: Path) -> Path:
    return root / "clips" / _SYNCED_NAME


def _read_synced(root: Path) -> set[str]:
    path = _synced_file(root)
    if not path.is_file():
        return set()
    return {line for line in path.read_text(encoding="utf-8").splitlines() if line}


def _resolve_media_root(remote: str) -> Path:
    named = os.environ.get("CLIP_FARM_SYNC_MEDIA_ROOT", "").strip()
    if named:
        return Path(named)
    from handoff.vps_mirror import media_root_from_remote

    return media_root_from_remote(remote)


def _remember_synced(root: Path, sources: Sequence[str]) -> None:
    """Sync deletes the laptop copy; remember the tray path so the next run does not re-send it."""
    path = _synced_file(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for source in sources:
            handle.write(source + "\n")
