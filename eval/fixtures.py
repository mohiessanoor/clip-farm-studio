"""Local eval fixtures. Media stays off git; duration stays inside the probe cap."""

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

from domain.probe import MAX_DURATION_SECONDS

REPO_ROOT = Path(__file__).resolve().parents[1]


class FixtureError(Exception):
    """Illegal fixture catalog or fixture entry."""


def _blank(value: str | None) -> bool:
    return value is None or not str(value).strip()


@dataclass(frozen=True)
class EvalFixture:
    id: str
    media_path: Path
    chat_path: Path | None = None
    duration_seconds: float | None = None

    def __post_init__(self) -> None:
        if _blank(self.id):
            raise FixtureError("id is required")
        if self.duration_seconds is None:
            return
        duration = float(self.duration_seconds)
        if not math.isfinite(duration) or duration <= 0 or duration > MAX_DURATION_SECONDS:
            raise FixtureError("duration_seconds is outside the four-hour probe cap")


def load_catalog(path: Path, *, skip_missing: bool = False) -> tuple[EvalFixture, ...]:
    catalog_path = Path(path).resolve()
    payload = json.loads(catalog_path.read_text(encoding="utf-8"))
    entries = payload.get("fixtures")
    if not entries:
        raise FixtureError("fixture catalog is empty")
    ids = [str(entry.get("id") or "") for entry in entries]
    if len(ids) != len(set(ids)):
        raise FixtureError("fixture ids must be unique")
    loaded: list[EvalFixture] = []
    for entry in entries:
        fixture = _fixture_from_entry(entry, catalog_path.parent)
        if not fixture.media_path.is_file() or (
            fixture.chat_path is not None and not fixture.chat_path.is_file()
        ):
            if skip_missing and not fixture.media_path.is_file():
                continue
            raise FixtureError(f"fixture {fixture.id} media or chat is missing")
        if _is_git_tracked(fixture.media_path):
            raise FixtureError("fixture media must not be a git-tracked file")
        loaded.append(fixture)
    return tuple(loaded)


def _fixture_from_entry(entry: dict[str, object], base: Path) -> EvalFixture:
    raw_media = entry.get("media_path")
    if _blank(raw_media):  # type: ignore[arg-type]
        raise FixtureError(f"fixture {entry.get('id')} media_path is required")
    media = _resolve(base, raw_media)
    raw_chat = entry.get("chat_path")
    chat = None if raw_chat in (None, "") else _resolve(base, raw_chat)
    duration = entry.get("duration_seconds")
    return EvalFixture(
        id=str(entry.get("id") or ""),
        media_path=media,
        chat_path=chat,
        duration_seconds=None if duration is None else float(duration),
    )


def _resolve(base: Path, value: object) -> Path:
    path = Path(str(value))
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def _is_git_tracked(path: Path) -> bool:
    result = subprocess.run(
        ["git", "ls-files", "--error-unmatch", str(path)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0
