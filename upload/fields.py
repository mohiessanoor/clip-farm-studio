"""Pack listing fields to a platform's title and caption limits. The file stays."""

from __future__ import annotations

from listing import Listing


def packed_hashtags(listing: Listing) -> str:
    tags: list[str] = []
    for raw in listing.hashtags:
        cleaned = str(raw).lstrip("#").strip()
        if cleaned:
            tags.append(f"#{cleaned}")
    return " ".join(tags)


def pack_title(listing: Listing, limit: int) -> str:
    title = " ".join(listing.title.split()) or "clip"
    return title[:limit]


def pack_description(listing: Listing, limit: int) -> str:
    tags = packed_hashtags(listing)
    body = listing.description
    if not tags:
        return body[:limit]
    if len(tags) >= limit:
        return tags[:limit]
    room = limit - len(tags) - 2
    if room <= 0:
        return tags[:limit]
    trimmed = body[:room].rstrip()
    if not trimmed:
        return tags[:limit]
    return f"{trimmed}\n\n{tags}"


def pack_caption(listing: Listing, limit: int) -> str:
    tags = packed_hashtags(listing)
    body = " ".join(listing.description.split())
    if not tags:
        return body[:limit] if body else "clip"
    if len(tags) >= limit:
        return tags[:limit]
    room = limit - len(tags) - 1
    if room <= 0:
        return tags[:limit]
    trimmed = body[:room].rstrip()
    if not trimmed:
        return tags[:limit]
    return f"{trimmed} {tags}"
