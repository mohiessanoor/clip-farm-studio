"""Which worthy rows take a seat. The platforms share each kind, with a cap each."""

from collections import Counter

from domain.candidate import (
    Candidate,
    CandidateKind,
    CandidateState,
    Platform,
    same_show,
    seat_rank,
    show_key,
)

LIVE_SEATS = 3
VOD_SEATS = 3
# Within one kind, no platform holds more than two of its three seats. The third
# seat goes to the next platform that cleared the floor, or stays empty.
PLATFORM_CAP = 2

Rows = tuple[Candidate, ...] | list[Candidate]


def seats_for_look(
    candidates: Rows,
    *,
    taken: Rows = (),
) -> tuple[Candidate, ...]:
    """The three best live rows and the three best VODs.

    A live row ranks by concurrent viewers. A VOD ranks by views per hour since it
    went up. A passed row is not a seat. A second URL for a show already seated, or
    filed in the last 48 hours, is not a seat. One channel takes at most one seat
    in the look. A platform holds at most two seats in a kind. The rows left over
    stay worthy: they are the spares a failed cook of that kind can take.
    """
    held = list(taken)
    # Creator uniqueness is per look only. Prior-look `taken` blocks via same_show.
    look_channels: list[Candidate] = []
    live = _seat_kind(candidates, CandidateKind.LIVE, LIVE_SEATS, held, look_channels)
    vods = _seat_kind(candidates, CandidateKind.VOD, VOD_SEATS, held, look_channels)
    return (*live, *vods)


def next_spare(
    spares: Rows,
    *,
    held: Rows,
    seated: Rows,
) -> Candidate | None:
    """The best spare of one kind, under the same two rules as a seat.

    `held` is every show filed in the last 48 hours, failed cooks included: a failed
    show is not offered again on another URL. A channel already seated is not a spare.
    `seated` is this look's seats of that kind that did not fail: they count toward
    each platform's cap.
    """
    counts = Counter(candidate.platform for candidate in seated)
    picked = _pick(
        _ranked(spares),
        list(held),
        counts,
        1,
        look_channels=list(seated),
    )
    return picked[0] if picked else None


def _seat_kind(
    candidates: Rows,
    kind: CandidateKind,
    limit: int,
    held: list[Candidate],
    look_channels: list[Candidate],
) -> tuple[Candidate, ...]:
    worthy = [
        candidate
        for candidate in candidates
        if candidate.state is CandidateState.WORTHY and candidate.kind is kind
    ]
    return _pick(_ranked(worthy), held, Counter(), limit, look_channels=look_channels)


def _ranked(candidates: Rows) -> list[Candidate]:
    return sorted(candidates, key=lambda candidate: (-seat_rank(candidate), candidate.id))

#apply rules
def _pick(
    ranked: list[Candidate],
    held: list[Candidate],
    counts: Counter[Platform],
    limit: int,
    *,
    look_channels: list[Candidate],
) -> tuple[Candidate, ...]:
    found: list[Candidate] = []
    channels = {key for key in (show_key(row.creator) for row in look_channels) if key}
    for candidate in ranked:
        if counts[candidate.platform] >= PLATFORM_CAP:
            continue
        if any(same_show(candidate, other) for other in held):
            continue
        channel = show_key(candidate.creator)
        if channel and channel in channels:
            continue
        found.append(candidate)
        held.append(candidate)
        look_channels.append(candidate)
        counts[candidate.platform] += 1
        if channel:
            channels.add(channel)
        if len(found) == limit:
            break
    return tuple(found)
