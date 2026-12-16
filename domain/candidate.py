"""A discovered stream or VOD. Not a job, and not one of a job's four states."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

from domain.job import JobStatus
from domain.source import url_source

_TITLE_LIMIT = 140
_CHANNEL_NAME_LIMIT = 100
_LANGUAGE_TAG_LIMIT = 16
# Two rows more than six hours apart are two broadcasts, even with one title.
_SAME_SHOW_HOURS = 6
# A short title can be a substring of an unrelated one. A long one cannot.
_CONTAINED_TITLE_MIN = 24
# A VOD under an hour old is judged as one hour old. A fresh upload has no pace yet.
_PACE_FLOOR_HOURS = 1.0


class CandidateError(Exception):
    """The candidate is missing a fact, or a transition is illegal."""


class Platform(Enum):
    TWITCH = "twitch"
    YOUTUBE = "youtube"
    KICK = "kick"


class CandidateKind(Enum):
    """A live channel and a finished video share a platform. They do not share a seat."""

    LIVE = "live"
    VOD = "vod"


class CandidateState(Enum):
    FOUND = "found"
    WORTHY = "worthy"
    PASSED = "passed"
    ADMITTED = "admitted"

#modelling protection. Candidates and jobs are separate domains.
def _states_do_not_reuse_job_words() -> None:
    job_words = {status.value for status in JobStatus}
    shared = {state.value for state in CandidateState} & job_words
    if shared:
        raise CandidateError(f"candidate states reuse job words: {sorted(shared)}")


_states_do_not_reuse_job_words()


def show_key(title: str) -> str:
    """The show, not the URL. Two platforms of the same match share this key."""
    return "".join(character.casefold() for character in title if character.isalnum())


def declared_language(raw: object) -> str | None:
    """A platform language tag. A title, a blank, or a sentence is not one."""
    if not isinstance(raw, str):
        return None
    token = raw.strip()
    if not token or len(token) > _LANGUAGE_TAG_LIMIT:
        return None
    if any(not (character.isalnum() or character in "-_") for character in token):
        return None
    return token


@dataclass(frozen=True)
class Candidate:
    id: str
    platform: Platform
    url: str
    title: str
    creator: str
    discovered_at: datetime
    viewer_count: int | None
    state: CandidateState
    kind: CandidateKind
    job_id: str | None = None
    language: str | None = None
    # When the broadcast began (live) or the video went up (VOD). Unknown is None.
    started_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise CandidateError("candidate id is empty")
        url_source(self.url)
        if not self.title.strip() or len(self.title) > _TITLE_LIMIT:
            raise CandidateError("title is missing or too long")
        if not self.creator.strip() or len(self.creator) > _CHANNEL_NAME_LIMIT:
            raise CandidateError("creator is missing or too long")
        if self.viewer_count is not None and self.viewer_count < 0:
            raise CandidateError("viewer count is negative")
        if self.state is CandidateState.ADMITTED and not (self.job_id and self.job_id.strip()):
            raise CandidateError("admitted candidate has no job")
        if self.state is not CandidateState.ADMITTED and self.job_id is not None:
            raise CandidateError("only an admitted candidate has a job")
        if self.language is not None and declared_language(self.language) != self.language:
            raise CandidateError("language is not a language tag")


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def _clock(candidate: Candidate) -> datetime:
    return _utc(candidate.started_at or candidate.discovered_at)


def same_show(first: Candidate, second: Candidate) -> bool:
    """One broadcast on two URLs. Titles and creators are different spellings of it.

    Both rows must be the same kind and start within six hours of each other.
    Then the title decides: equal keys, or a long title inside a longer one
    ("Match 3 | Group A" inside "Match 3 | Group A - Day 2 LIVE"). Across platforms
    the same creator in that window is the same show even when the titles differ.
    """
    if first.kind is not second.kind:
        return False
    if abs(_clock(first) - _clock(second)) > timedelta(hours=_SAME_SHOW_HOURS):
        return False
    first_title, second_title = show_key(first.title), show_key(second.title)
    if first_title and first_title == second_title:
        return True
    shorter, longer = sorted((first_title, second_title), key=len)
    if len(shorter) >= _CONTAINED_TITLE_MIN and shorter in longer:
        return True
    if first.platform is second.platform:
        return False
    creator = show_key(first.creator)
    return bool(creator) and creator == show_key(second.creator)


def seat_rank(candidate: Candidate) -> float:
    """What a row is worth when it competes for a seat.

    A live row is its concurrent viewers. A VOD is viewers per hour since it went
    up, because a lifetime total only measures age. A row with no count ranks below
    every row that has one.
    """
    if candidate.viewer_count is None:
        return -1.0
    if candidate.kind is CandidateKind.LIVE or candidate.started_at is None:
        return float(candidate.viewer_count)
    age = _utc(candidate.discovered_at) - _clock(candidate)
    hours = max(_PACE_FLOOR_HOURS, age.total_seconds() / 3600)
    return candidate.viewer_count / hours
