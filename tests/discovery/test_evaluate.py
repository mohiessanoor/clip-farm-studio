"""Titles do not get a stream in. The viewer count and the declared language do."""

from datetime import datetime, timezone

from domain.candidate import Candidate, CandidateKind, CandidateState, Platform
from discovery.evaluate import MIN_VIEWERS, evaluate


def _found(
    viewers: int | None,
    title: str = "please clip me",
    language: str | None = "en",
    *,
    creator: str = "example",
) -> Candidate:
    return Candidate(
        id="cand-1",
        platform=Platform.TWITCH,
        url="https://www.twitch.tv/example",
        title=title,
        creator=creator,
        discovered_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
        viewer_count=viewers,
        state=CandidateState.FOUND,
        kind=CandidateKind.LIVE,
        language=language,
    )


def test_a_title_alone_is_not_worth_a_job() -> None:
    assert evaluate(_found(None, title="HUGE DRAMA")).state is CandidateState.PASSED


def test_the_viewer_floor_is_the_evidence() -> None:
    assert evaluate(_found(MIN_VIEWERS - 1)).state is CandidateState.PASSED
    assert evaluate(_found(MIN_VIEWERS)).state is CandidateState.WORTHY


def test_the_same_count_decides_the_same_way_whatever_the_title() -> None:
    assert evaluate(_found(MIN_VIEWERS, "a")).state is evaluate(_found(MIN_VIEWERS, "zzzz")).state


def test_a_declared_english_tag_is_required() -> None:
    assert evaluate(_found(MIN_VIEWERS, language="en-US")).state is CandidateState.WORTHY
    assert evaluate(_found(MIN_VIEWERS, language="de")).state is CandidateState.PASSED
    assert evaluate(_found(MIN_VIEWERS, language=None)).state is CandidateState.PASSED


def test_a_religious_title_is_passed() -> None:
    assert evaluate(_found(MIN_VIEWERS, "Sunday Service with Pastor Jerry")).state is CandidateState.PASSED
    assert evaluate(_found(MIN_VIEWERS, creator="Pastor Jerry Eze")).state is CandidateState.PASSED
    assert evaluate(_found(MIN_VIEWERS, "ranked grind")).state is CandidateState.WORTHY


def test_religious_linked_to_entertainment_stays_worthy() -> None:
    assert (
        evaluate(_found(MIN_VIEWERS, "Pastor Roast Comedy Special")).state
        is CandidateState.WORTHY
    )
    assert (
        evaluate(_found(MIN_VIEWERS, "Church Service Reaction Podcast")).state
        is CandidateState.WORTHY
    )
