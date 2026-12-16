"""Which scored clips go up today, which wait one day, and which are reviewed.

A clip is cooked, scored, and placed on this shelf with the clips already waiting.
At most one clip per stream may be uploaded: only that stream's highest score
enters the shelf ranking. The ten highest of those stay. The first five of those
go up that day (successful library → listing → sync when Stage 6 exists). The rest of those
ten stay only when they were cooked today. A clip that already waited, and is
not one of the five that go up, is discarded into the unsuccessful library for
operator review. Extra clips from a stream that already has a winner follow the
same unsuccessful path. Unsuccessful clips stay on the laptop for REVIEW_DAYS,
then are deleted from disk. They are never uploaded.
"""

from dataclasses import dataclass

from domain.library import REVIEW_DAYS

PUBLISH = 5
KEEP = 10

# Re-export so callers can read the review TTL next to shelf constants.
__all__ = [
    "PUBLISH",
    "KEEP",
    "REVIEW_DAYS",
    "ScoredClip",
    "Shelf",
    "arrange_shelf",
]


@dataclass(frozen=True)
class ScoredClip:
    """One cooked clip. `held` means it already waited a day.

    `stream` is the show identity (job id or stream slug). Empty means the path
    alone is the stream key.
    """

    path: str
    score: float
    held: bool = False
    stream: str = ""


@dataclass(frozen=True)
class Shelf:
    publish: tuple[ScoredClip, ...]
    carry: tuple[ScoredClip, ...]
    # Discarded for upload: copy into unsuccessful library for REVIEW_DAYS.
    remove: tuple[ScoredClip, ...]


def arrange_shelf(clips: tuple[ScoredClip, ...] | list[ScoredClip]) -> Shelf:
    """Rank one winner per stream. Publish five. Carry today's remainder of the ten."""
    ranked = tuple(sorted(clips, key=lambda clip: (-clip.score, clip.path)))
    winners: list[ScoredClip] = []
    taken: set[str] = set()
    for clip in ranked:
        key = _stream_key(clip)
        if key in taken:
            continue
        taken.add(key)
        winners.append(clip)
    kept = tuple(winners[:KEEP])
    publish = kept[:PUBLISH]
    staying = {clip.path for clip in publish}
    carry = tuple(clip for clip in kept[PUBLISH:] if not clip.held)
    staying.update(clip.path for clip in carry)
    remove = tuple(clip for clip in ranked if clip.path not in staying)
    return Shelf(publish=publish, carry=carry, remove=remove)


def _stream_key(clip: ScoredClip) -> str:
    named = clip.stream.strip()
    return named if named else clip.path
