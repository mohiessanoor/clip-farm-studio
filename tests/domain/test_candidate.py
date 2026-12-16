"""A candidate is a note about a stream. It is not a job."""

from datetime import datetime, timedelta, timezone

import pytest

from domain.candidate import (
    Candidate,
    CandidateError,
    CandidateKind,
    CandidateState,
    Platform,
    same_show,
    seat_rank,
    show_key,
)
from domain.job import JobStatus
from domain.source import SourceError

_NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


def _candidate(**overrides: object) -> Candidate:
    fields: dict[str, object] = {
        "id": "cand-1",
        "platform": Platform.TWITCH,
        "url": "https://www.twitch.tv/example",
        "title": "a live show",
        "creator": "example",
        "discovered_at": _NOW,
        "viewer_count": 80,
        "state": CandidateState.FOUND,
        "kind": CandidateKind.LIVE,
    }
    fields.update(overrides)
    return Candidate(**fields)  # type: ignore[arg-type]


def test_candidate_states_are_not_job_states() -> None:
    assert not {state.value for state in CandidateState} & {status.value for status in JobStatus}


def test_the_same_match_on_two_platforms_shares_a_show_key() -> None:
    title = "Natus Vincere vs. Aurora Gaming - PGL Major Singapore 2026"
    assert show_key(title) == show_key(title.lower())
    assert show_key(title) != show_key("summit1g wow 60 rogue stuff")


def test_a_url_without_a_host_is_refused() -> None:
    with pytest.raises(SourceError):
        _candidate(url="http://:8080/x")


def test_a_long_title_is_refused() -> None:
    with pytest.raises(CandidateError, match="title"):
        _candidate(title="x" * 141)


def test_a_sentence_is_not_a_language_tag() -> None:
    with pytest.raises(CandidateError, match="language"):
        _candidate(language="this is english")


def test_an_admitted_candidate_names_its_job() -> None:
    with pytest.raises(CandidateError, match="no job"):
        _candidate(state=CandidateState.ADMITTED)
    admitted = _candidate(state=CandidateState.ADMITTED, job_id="job-1")
    assert admitted.job_id == "job-1"


def test_the_same_show_matches_equal_titles_and_cross_platform_creators() -> None:
    title = "Natus Vincere vs. Aurora Gaming - PGL Major Singapore 2026"
    twitch = _candidate(id="tw", title=title, creator="PGL", url="https://www.twitch.tv/pgl")
    youtube = _candidate(
        id="yt",
        platform=Platform.YOUTUBE,
        url="https://www.youtube.com/watch?v=Rca6vZG6coc",
        title=title,
        creator="PGL",
    )
    assert same_show(twitch, youtube)
    coconut_twitch = _candidate(
        id="tw-c",
        title="ranked grind",
        creator="CoconutB",
        url="https://www.twitch.tv/coconutb",
    )
    coconut_youtube = _candidate(
        id="yt-c",
        platform=Platform.YOUTUBE,
        url="https://www.youtube.com/watch?v=abcdefghijk",
        title="ROBBING THE RUN",
        creator="Coconut B",
    )
    assert same_show(coconut_twitch, coconut_youtube)
    assert not same_show(twitch, coconut_twitch)


def test_a_vod_ranks_by_views_per_hour_of_age() -> None:
    young = _candidate(
        id="young",
        kind=CandidateKind.VOD,
        url="https://www.twitch.tv/videos/1",
        viewer_count=1000,
        started_at=_NOW - timedelta(hours=2),
    )
    old = _candidate(
        id="old",
        kind=CandidateKind.VOD,
        url="https://www.twitch.tv/videos/2",
        viewer_count=3000,
        started_at=_NOW - timedelta(hours=10),
    )
    assert seat_rank(young) == 500.0
    assert seat_rank(old) == 300.0
    assert seat_rank(young) > seat_rank(old)
