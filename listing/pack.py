"""Build a listing from spoken text and write sibling listing.json."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from listing.channels import (
    CHANNEL_ALLOWLISTS,
    CHANNEL_DEFAULTS,
    CHANNEL_FOOTERS,
    MAX_HASHTAGS,
    require_channel,
)
from listing.description import rewrite_description
from listing.topics import topic_tokens_from_text

_UNSUCCESSFUL_MARKER = ("clips", "unsuccessful")
_QWEN_BATCH_CAP = 5


@dataclass(frozen=True)
class Listing:
    title: str
    description: str
    hashtags: tuple[str, ...]


@dataclass(frozen=True)
class BatchClip:
    mp4_path: Path
    clip_text: str
    reason: str | None = None


@dataclass(frozen=True)
class ListingTelemetry:
    qwen_calls: int
    qwen_successes: int
    fallback_used_count: int
    per_clip_fallback: dict[str, bool]


@dataclass(frozen=True)
class BatchListingOutcome:
    written: tuple[Path, ...]
    telemetry: ListingTelemetry


def build_listing(
    clip_text: str,
    *,
    reason: str | None = None,
    channel: str = "misc",
    topic_tokens: tuple[str, ...] = (),
    qwen_client=None,
) -> Listing:
    key = require_channel(channel)
    spoken = clip_text if clip_text is not None else ""
    title = _title(spoken, reason)
    if qwen_client is None:
        description = spoken + CHANNEL_FOOTERS[key]
    else:
        # Topic tokens stay on the hashtag path; the prompt only sees transcript + reason.
        description = rewrite_description(
            spoken,
            reason="" if reason is None else reason,
            channel=key,
            qwen_client=qwen_client,
        ).description
    mined = topic_tokens_from_text(spoken)
    hashtags = _hashtags(key, mined + tuple(topic_tokens))
    return Listing(title=title, description=description, hashtags=hashtags)


def write_batch_listings(clips, *, channel, qwen_client) -> BatchListingOutcome:
    key = require_channel(channel)
    written: list[Path] = []
    qwen_calls = 0
    qwen_successes = 0
    fallback_used_count = 0
    per_clip_fallback: dict[str, bool] = {}

    for clip in clips:
        mp4 = Path(clip.mp4_path)
        if _is_unsuccessful_library_path(mp4):
            continue
        base = build_listing(clip.clip_text, reason=clip.reason, channel=key)
        description = base.description
        used_fallback = False
        if qwen_client is not None and qwen_calls < _QWEN_BATCH_CAP:
            qwen_calls += 1
            try:
                result = rewrite_description(
                    clip.clip_text if clip.clip_text is not None else "",
                    reason="" if clip.reason is None else clip.reason,
                    channel=key,
                    qwen_client=qwen_client,
                )
            except Exception:
                result = None
            if result is None or result.fallback_used:
                used_fallback = True
                fallback_used_count += 1
                description = base.description if result is None else result.description
            else:
                qwen_successes += 1
                description = result.description
        elif qwen_client is not None:
            used_fallback = True
            fallback_used_count += 1
        item = Listing(title=base.title, description=description, hashtags=base.hashtags)
        written.append(write_listing(mp4, item))
        per_clip_fallback[mp4.stem] = used_fallback

    return BatchListingOutcome(
        written=tuple(written),
        telemetry=ListingTelemetry(
            qwen_calls=qwen_calls,
            qwen_successes=qwen_successes,
            fallback_used_count=fallback_used_count,
            per_clip_fallback=per_clip_fallback,
        ),
    )


def write_listing(mp4_path: Path | str, listing: Listing) -> Path:
    mp4 = Path(mp4_path)
    if _is_unsuccessful_library_path(mp4):
        raise ValueError(f"unsuccessful clips do not get a listing: {mp4}")
    dest = mp4.parent / "listing.json"
    payload = {
        "title": listing.title,
        "description": listing.description,
        "hashtags": list(listing.hashtags),
    }
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dest


def require_listing(mp4_path: Path | str) -> Path:
    mp4 = Path(mp4_path)
    dest = mp4.parent / "listing.json"
    if not dest.is_file():
        raise FileNotFoundError(f"listing.json missing for clip {mp4.stem}")
    return dest


def read_listing(mp4_path: Path | str) -> Listing:
    dest = require_listing(mp4_path)
    payload = json.loads(dest.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"listing.json is not an object for clip {Path(mp4_path).stem}")
    raw_tags = payload.get("hashtags") or []
    if not isinstance(raw_tags, list):
        raise ValueError(f"listing.json hashtags are not a list for clip {Path(mp4_path).stem}")
    return Listing(
        title=str(payload.get("title") or ""),
        description=str(payload.get("description") or ""),
        hashtags=tuple(str(tag) for tag in raw_tags),
    )


def _title(spoken: str, reason: str | None) -> str:
    if reason is not None and reason.strip():
        hook = _single_line(reason)
    else:
        hook = _hook_from_spoken(spoken)
    if len(hook) > 100:
        hook = hook[:100].rstrip()
    return hook


def _hook_from_spoken(spoken: str) -> str:
    line = _single_line(spoken)
    for sep in (". ", "! ", "? "):
        head, found, _rest = line.partition(sep)
        if found and head:
            return head
    return line


def _single_line(text: str) -> str:
    return " ".join(text.split())


def _hashtags(channel: str, topic_tokens: tuple[str, ...]) -> tuple[str, ...]:
    allow = CHANNEL_ALLOWLISTS[channel]
    chosen: list[str] = []
    seen: set[str] = set()

    def _add(tag: str) -> None:
        cleaned = tag.lstrip("#").strip()
        if not cleaned or "#" in cleaned:
            return
        key = cleaned.lower()
        if key not in allow or key in seen:
            return
        if len(chosen) >= MAX_HASHTAGS:
            return
        seen.add(key)
        chosen.append(cleaned)

    for tag in CHANNEL_DEFAULTS[channel]:
        _add(tag)
    for token in topic_tokens:
        _add(token)
    return tuple(chosen)


def _is_unsuccessful_library_path(mp4: Path) -> bool:
    # Resolve first so "../unsuccessful" and symlinks cannot hide the folder;
    # casefold because Windows/macOS filesystems are case-insensitive.
    parts = tuple(part.casefold() for part in mp4.resolve().parts)
    for index in range(len(parts) - 1):
        if parts[index : index + 2] == _UNSUCCESSFUL_MARKER:
            return True
    return False
