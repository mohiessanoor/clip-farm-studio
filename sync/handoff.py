"""rsync the day's publish five (mp4 + listing.json) and drop laptop copies after land."""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from config.loader import safe_subprocess_env
from listing import require_listing

_UNSUCCESSFUL_MARKER = ("clips", "unsuccessful")
_OBJECT_STORE_PREFIXES = ("s3://", "r2://")
# Protocol stream dropped (exit 12) or the same sentence in stderr: wait, then try again.
CONNECTION_RETRY_SECONDS = 5 * 60

Runner = Callable[..., subprocess.CompletedProcess[str]]
Sleeper = Callable[[float], None]


class SyncError(Exception):
    """The rsync handoff did not land; laptop copies stay."""


@dataclass(frozen=True)
class SyncItem:
    mp4: Path
    listing: Path


@dataclass(frozen=True)
class SyncBatch:
    items: tuple[SyncItem, ...]


def plan_batch(mp4_paths: Sequence[Path | str]) -> SyncBatch:
    if not mp4_paths:
        raise ValueError("sync batch is empty")

    items: list[SyncItem] = []
    seen: set[Path] = set()
    for raw in mp4_paths:
        mp4 = Path(raw)
        if _is_unsuccessful_library_path(mp4):
            raise ValueError(f"unsuccessful clips do not sync: {mp4}")
        if not mp4.is_file():
            raise FileNotFoundError(f"mp4 missing for clip {mp4.stem}")
        key = mp4.resolve()
        if key in seen:
            raise ValueError(f"duplicate clip in sync batch: {mp4}")
        seen.add(key)
        listing = require_listing(mp4)
        items.append(SyncItem(mp4=mp4, listing=listing))
    return SyncBatch(items=tuple(items))


def rsync_argv(batch: SyncBatch, *, remote: str) -> list[str]:
    destination = _require_rsync_remote(remote)
    sources: list[str] = []
    for item in batch.items:
        sources.append(_clip_relative_source(item.mp4))
        sources.append(_clip_relative_source(item.listing))
    # -R + "/./" anchor keeps "<clip_dir>/<file>" at the remote, so every clip's
    # sibling listing.json lands in its own directory instead of colliding.
    return ["rsync", "-aR", "--", *sources, destination]


def _rsync_local_path(path: Path) -> str:
    """Spell a local path for MSYS rsync argv.

    Rsync treats ``name:path`` as remote. Windows ``C:/Users/...`` matches that
    shape (host ``C``). MSYS mounts the volume at ``/c/...``, which cannot be
    read as a remote.
    """
    text = path.as_posix()
    if len(text) >= 2 and text[1] == ":" and text[0].isalpha():
        letter = text[0].casefold()
        rest = text[2:] or "/"
        if not rest.startswith("/"):
            rest = f"/{rest}"
        return f"/{letter}{rest}"
    return text


def _clip_relative_source(path: Path) -> str:
    anchor = _rsync_local_path(path.parent.parent)
    return f"{anchor}/./{path.parent.name}/{path.name}"


def sync_batch(
    batch: SyncBatch,
    *,
    remote: str,
    runner: Runner | None = None,
    sleeper: Sleeper | None = None,
    connection_retry_seconds: float = CONNECTION_RETRY_SECONDS,
    max_connection_retries: int | None = None,
) -> None:
    """Run rsync once. On connection closure, wait and retry.

    ``max_connection_retries`` is how many waits after the first closure.
    ``None`` keeps waiting until the stream lands. Other rsync failures still fail
    immediately and leave the laptop copies.
    """
    _require_batch_still_listed(batch)
    argv = rsync_argv(batch, remote=remote)
    env = safe_subprocess_env()
    run = runner if runner is not None else _run_rsync
    sleep = sleeper if sleeper is not None else time.sleep
    closures = 0
    while True:
        try:
            completed = run(argv, env=env)
        except OSError as exc:
            raise SyncError(f"rsync did not start: {exc}") from exc
        if completed.returncode == 0:
            _delete_landed_copies(batch)
            return
        detail = (completed.stderr or completed.stdout or "").strip()
        if not _is_connection_closure(completed.returncode, detail):
            raise SyncError(f"rsync exited {completed.returncode}: {detail}")
        if max_connection_retries is not None and closures >= max_connection_retries:
            raise SyncError(f"rsync exited {completed.returncode}: {detail}")
        closures += 1
        print(
            f"rsync connection closed; retry {closures} in {connection_retry_seconds:.0f}s",
            file=sys.stderr,
        )
        sleep(connection_retry_seconds)


def _is_connection_closure(returncode: int, detail: str) -> bool:
    if returncode == 12:
        return True
    lowered = detail.casefold()
    return (
        "connection unexpectedly closed" in lowered
        or "connection reset by peer" in lowered
    )


def _require_rsync_remote(remote: str) -> str:
    destination = remote.strip() if remote is not None else ""
    if not destination:
        raise ValueError("rsync remote is blank")
    lowered = destination.lower()
    for prefix in _OBJECT_STORE_PREFIXES:
        if lowered.startswith(prefix):
            raise ValueError(f"sync is rsync, not object storage: {remote}")
    return destination


def _require_batch_still_listed(batch: SyncBatch) -> None:
    for item in batch.items:
        if not item.mp4.is_file():
            raise FileNotFoundError(f"mp4 missing for clip {item.mp4.stem}")
        require_listing(item.mp4)


def _delete_landed_copies(batch: SyncBatch) -> None:
    for item in batch.items:
        item.mp4.unlink()
        item.listing.unlink()


def _run_rsync(argv: list[str], *, env: dict[str, str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


def _is_unsuccessful_library_path(mp4: Path) -> bool:
    # Resolve first so "../unsuccessful" and symlinks cannot hide the folder;
    # casefold because Windows/macOS filesystems are case-insensitive.
    parts = tuple(part.casefold() for part in mp4.resolve().parts)
    for index in range(len(parts) - 1):
        if parts[index : index + 2] == _UNSUCCESSFUL_MARKER:
            return True
    return False
