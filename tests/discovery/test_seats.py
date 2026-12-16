"""Three live seats and three VOD seats. The platforms share each kind, with a cap."""

from datetime import datetime, timedelta, timezone

from discovery.seats import seats_for_look
from domain.candidate import Candidate, CandidateKind, CandidateState, Platform

_NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)


def _row(
    candidate_id: str,
    viewers: int,
    kind: CandidateKind,
    state: CandidateState = CandidateState.WORTHY,
    *,
    platform: Platform = Platform.TWITCH,
    title: str | None = None,
    creator: str | None = None,
    started_at: datetime | None = None,
) -> Candidate:
    if platform is Platform.YOUTUBE:
        url = f"https://www.youtube.com/watch?v={candidate_id}"
    elif platform is Platform.KICK:
        url = f"https://kick.com/{candidate_id}"
    elif kind is CandidateKind.VOD:
        url = f"https://www.twitch.tv/videos/{candidate_id}"
    else:
        url = f"https://www.twitch.tv/{candidate_id}"
    return Candidate(
        id=candidate_id,
        platform=platform,
        url=url,
        title=title or f"{candidate_id} show",
        creator=creator or candidate_id,
        discovered_at=_NOW,
        viewer_count=viewers,
        state=state,
        kind=kind,
        language="en",
        started_at=started_at,
    )


def test_the_three_busiest_of_each_kind_take_the_seats() -> None:
    live = [
        _row(f"live{index}", viewers, CandidateKind.LIVE, platform=platform)
        for index, (viewers, platform) in enumerate(
            (
                (10, Platform.TWITCH),
                (80, Platform.TWITCH),
                (50, Platform.YOUTUBE),
                (40, Platform.KICK),
            )
        )
    ]
    vods = [
        _row(
            f"vod{index}",
            viewers,
            CandidateKind.VOD,
            platform=platform,
            started_at=_NOW - timedelta(hours=2),
        )
        for index, (viewers, platform) in enumerate(
            (
                (9, Platform.TWITCH),
                (70, Platform.TWITCH),
                (60, Platform.YOUTUBE),
                (30, Platform.YOUTUBE),
            )
        )
    ]
    seated = seats_for_look([*live, *vods, _row("quiet", 100, CandidateKind.LIVE, CandidateState.PASSED)])
    assert [item.id for item in seated] == ["live1", "live2", "live3", "vod1", "vod2", "vod3"]


def test_the_same_match_on_two_platforms_takes_one_seat() -> None:
    title = "Natus Vincere vs. Aurora Gaming - PGL Major Singapore 2026"
    youtube = _row(
        "yt-pgl",
        58610,
        CandidateKind.LIVE,
        platform=Platform.YOUTUBE,
        title=title,
        creator="PGL",
    )
    twitch = _row(
        "tw-pgl",
        49642,
        CandidateKind.LIVE,
        title=title,
        creator="PGL",
    )
    other = _row("summit", 9937, CandidateKind.LIVE)
    seated = seats_for_look([youtube, twitch, other])
    assert [item.id for item in seated] == ["yt-pgl", "summit"]


def test_a_show_already_on_the_book_does_not_take_a_seat() -> None:
    title = "Natus Vincere vs. Aurora Gaming - PGL Major Singapore 2026"
    held = _row("held-pgl", 1, CandidateKind.LIVE, title=title, creator="PGL")
    twitch = _row("tw-pgl", 49642, CandidateKind.LIVE, title=title, creator="PGL")
    seated = seats_for_look([twitch, _row("summit", 9937, CandidateKind.LIVE)], taken=[held])
    assert [item.id for item in seated] == ["summit"]


def test_a_prior_look_creator_is_not_a_48_hour_channel_ban() -> None:
    """same_show blocks the prior show; a later distinct broadcast may still seat."""
    prior = _row(
        "held-summit",
        1,
        CandidateKind.LIVE,
        title="yesterday grind",
        creator="summit1g",
        started_at=_NOW - timedelta(hours=20),
    )
    today = Candidate(
        id="summit-today",
        platform=Platform.TWITCH,
        url="https://www.twitch.tv/summit1g",
        title="ranked grind tonight",
        creator="summit1g",
        discovered_at=_NOW,
        viewer_count=12000,
        state=CandidateState.WORTHY,
        kind=CandidateKind.LIVE,
        language="en",
        started_at=_NOW,
    )
    other = _row("shroud", 9000, CandidateKind.LIVE)
    seated = seats_for_look([today, other], taken=[prior])
    assert [item.id for item in seated] == ["summit-today", "shroud"]


def test_a_platform_holds_at_most_two_seats_in_a_kind() -> None:
    live = [
        _row("tw1", 900, CandidateKind.LIVE),
        _row("tw2", 800, CandidateKind.LIVE),
        _row("tw3", 700, CandidateKind.LIVE),
        _row("yt1", 600, CandidateKind.LIVE, platform=Platform.YOUTUBE),
    ]
    seated = seats_for_look(live)
    assert [item.id for item in seated] == ["tw1", "tw2", "yt1"]


def test_one_channel_takes_at_most_one_seat() -> None:
    first = _row(
        "cookie1",
        8000000,
        CandidateKind.VOD,
        platform=Platform.YOUTUBE,
        creator="Cookie World",
        title="Cookie Live A",
        started_at=_NOW - timedelta(hours=2),
    )
    second = _row(
        "cookie2",
        7000000,
        CandidateKind.VOD,
        platform=Platform.YOUTUBE,
        creator="Cookie World",
        title="Cookie Live B",
        started_at=_NOW - timedelta(hours=2),
    )
    other = _row(
        "pmgc",
        2000000,
        CandidateKind.VOD,
        platform=Platform.YOUTUBE,
        creator="PUBG Mobile",
        title="PMGC watchparty",
        started_at=_NOW - timedelta(hours=2),
    )
    seated = seats_for_look([first, second, other])
    assert [item.id for item in seated] == ["cookie1", "pmgc"]


def test_a_faster_young_vod_beats_a_slower_old_one() -> None:
    young = _row(
        "young",
        1000,
        CandidateKind.VOD,
        started_at=_NOW - timedelta(hours=2),
    )
    old = _row(
        "old",
        3000,
        CandidateKind.VOD,
        platform=Platform.YOUTUBE,
        started_at=_NOW - timedelta(hours=10),
    )
    quiet = _row(
        "quiet",
        100,
        CandidateKind.VOD,
        platform=Platform.YOUTUBE,
        started_at=_NOW - timedelta(hours=2),
    )
    seated = seats_for_look([old, young, quiet])
    assert [item.id for item in seated] == ["young", "old", "quiet"]
