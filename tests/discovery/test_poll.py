"""One poll judges and files. The cadence is not this test. Admission is."""

import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
import psycopg
import pytest
from psycopg.rows import dict_row
from redis.exceptions import RedisError

from config.credentials import KickCredentials, TwitchCredentials, YouTubeDataCredentials
from discovery.admit import replace_failed_stream
from discovery.poll import poll_once
from discovery.seats import LIVE_SEATS
from domain.candidate import Candidate, CandidateKind, CandidateState, Platform
from domain.clip import Clip
from domain.job import CurrentStep, Job, JobStatus, job_new
from domain.source import url_source
from ledger import ensure_schema, fetch_candidate, insert_job, save_candidate
from rail.admit import WAITING_LIMIT

DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline_test",
)
ADMIN_DATABASE_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql://pipeline:pipeline@127.0.0.1:5434/pipeline",
)
_NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
_TWITCH = TwitchCredentials(client_id="client-1", access_token="token-secret")
_YOUTUBE = YouTubeDataCredentials(api_key="youtube-secret")
_KICK = KickCredentials(access_token="kick-secret")


class _Queue:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[object, ...]] = []

    def enqueue(self, func: object, *args: object, **kwargs: object) -> None:
        self.calls.append(args)
        if self.error is not None:
            raise self.error


@pytest.fixture(scope="session", autouse=True)
def pipeline_test_database() -> None:
    with psycopg.connect(ADMIN_DATABASE_URL, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = 'pipeline_test'"
        ).fetchone()
        if exists is None:
            conn.execute("CREATE DATABASE pipeline_test")
    with psycopg.connect(DATABASE_URL) as conn:
        ensure_schema(conn)


@pytest.fixture(autouse=True)
def empty_book() -> None:
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute("TRUNCATE jobs CASCADE")


@contextmanager
def _open_book():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        yield conn


def _clients(handler) -> dict[str, httpx.Client]:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return {"twitch": client, "youtube": client, "kick": client}


def _empty_elsewhere(request: httpx.Request, twitch: list[dict[str, object]]) -> httpx.Response:
    url = str(request.url)
    if "api.twitch.tv" in url:
        return httpx.Response(200, json={"data": twitch})
    if "googleapis.com" in url:
        return httpx.Response(200, json={"items": []})
    return httpx.Response(200, json={"data": [], "message": "ok", "pagination": {}})


def _stream(login: str, viewers: int, language: str = "en") -> dict[str, object]:
    return {
        "user_login": login,
        "user_name": login,
        "title": f"{login} live",
        "viewer_count": viewers,
        "language": language,
    }


def test_a_busy_stream_is_admitted_and_a_quiet_one_is_passed() -> None:
    queue = _Queue()
    judged = poll_once(
        _TWITCH,
        _YOUTUBE,
        _KICK,
        _open_book,
        queue,
        now=_NOW,
        clients=_clients(lambda request: _empty_elsewhere(request, [_stream("busy", 80), _stream("quiet", 3)])),
    )
    by_url = {item.url: item for item in judged}
    assert by_url["https://www.twitch.tv/busy"].state is CandidateState.ADMITTED
    assert by_url["https://www.twitch.tv/quiet"].state is CandidateState.PASSED
    assert queue.calls == [(by_url["https://www.twitch.tv/busy"].job_id,)]
    with _open_book() as conn:
        stored = fetch_candidate(conn, by_url["https://www.twitch.tv/busy"].platform, "https://www.twitch.tv/busy")
        jobs = conn.execute("SELECT count(*) AS n FROM jobs").fetchone()
    assert stored is not None and stored.state is CandidateState.ADMITTED
    assert jobs is not None and int(jobs["n"]) == 1


def test_a_busy_stream_in_another_language_is_passed() -> None:
    queue = _Queue()
    judged = poll_once(
        _TWITCH,
        _YOUTUBE,
        _KICK,
        _open_book,
        queue,
        now=_NOW,
        clients=_clients(lambda request: _empty_elsewhere(request, [_stream("german", 5000, "de")])),
    )
    assert judged[0].url == "https://www.twitch.tv/german"
    assert judged[0].state is CandidateState.PASSED
    assert queue.calls == []


def test_a_second_look_does_not_file_the_same_stream_again() -> None:
    queue = _Queue()
    client = _clients(lambda request: _empty_elsewhere(request, [_stream("busy", 80)]))
    poll_once(_TWITCH, _YOUTUBE, _KICK, _open_book, queue, now=_NOW, clients=client)
    poll_once(_TWITCH, _YOUTUBE, _KICK, _open_book, queue, now=_NOW, clients=client)
    assert len(queue.calls) == 1


def test_a_full_queue_leaves_the_candidate_worthy() -> None:
    with _open_book() as conn:
        for number in range(WAITING_LIMIT):
            insert_job(conn, job_new(f"waiting-{number}", url_source(f"https://example.com/{number}.mp4")))
    queue = _Queue()
    judged = poll_once(
        _TWITCH,
        _YOUTUBE,
        _KICK,
        _open_book,
        queue,
        now=_NOW,
        clients=_clients(lambda request: _empty_elsewhere(request, [_stream("late", 90)])),
    )
    assert judged[0].state is CandidateState.WORTHY
    assert queue.calls == []


def test_a_dead_list_does_not_drop_the_other_platforms() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.twitch.tv" in url:
            return httpx.Response(500, json={"message": "nope"})
        if "youtube/v3/search" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": {"videoId": "abcdefghijk"},
                            "snippet": {"title": "live now", "channelTitle": "Ada"},
                        }
                    ]
                },
            )
        if "youtube/v3/videos" in url:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "abcdefghijk",
                            "snippet": {
                                "title": "live now",
                                "channelTitle": "Ada",
                                "defaultAudioLanguage": "en",
                            },
                            "liveStreamingDetails": {"concurrentViewers": "80"},
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"data": [], "message": "ok", "pagination": {}})

    queue = _Queue()
    judged = poll_once(
        _TWITCH, _YOUTUBE, _KICK, _open_book, queue, now=_NOW, clients=_clients(handler)
    )
    assert [item.url for item in judged] == ["https://www.youtube.com/watch?v=abcdefghijk"]
    assert judged[0].state is CandidateState.ADMITTED
    assert len(queue.calls) == 1


def test_a_dead_rail_leaves_the_candidate_worthy_and_no_job() -> None:
    queue = _Queue(RedisError("redis down"))
    judged = poll_once(
        _TWITCH,
        _YOUTUBE,
        _KICK,
        _open_book,
        queue,
        now=_NOW,
        clients=_clients(lambda request: _empty_elsewhere(request, [_stream("late", 90)])),
    )
    assert judged[0].state is CandidateState.WORTHY
    with _open_book() as conn:
        jobs = conn.execute("SELECT count(*) AS n FROM jobs").fetchone()
    assert jobs is not None and int(jobs["n"]) == 0


def test_a_popular_vod_is_admitted_beside_the_live_list() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.twitch.tv/helix/games/top"):
            return httpx.Response(200, json={"data": [{"id": "21779", "name": "League of Legends"}]})
        if url.startswith("https://api.twitch.tv/helix/streams"):
            return httpx.Response(200, json={"data": [_stream("busy", 80)]})
        if url.startswith("https://api.twitch.tv/helix/videos"):
            if request.url.params["game_id"] != "509658":
                return httpx.Response(200, json={"data": []})
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "999",
                            "type": "archive",
                            "title": "the long one",
                            "user_name": "Tyrone",
                            "view_count": 9000,
                            "language": "en",
                            "duration": "1h0m0s",
                            "published_at": "2026-12-05T10:00:00Z",
                        }
                    ]
                },
            )
        if "kick.com" in url:
            assert url.startswith("https://api.kick.com/public/v2/livestreams")
            return httpx.Response(200, json={"data": [], "message": "ok", "pagination": {}})
        return httpx.Response(200, json={"items": []})

    queue = _Queue()
    judged = poll_once(
        _TWITCH, _YOUTUBE, _KICK, _open_book, queue, now=_NOW, clients=_clients(handler)
    )
    by_url = {item.url: item for item in judged}
    assert by_url["https://www.twitch.tv/busy"].state is CandidateState.ADMITTED
    assert by_url["https://www.twitch.tv/videos/999"].state is CandidateState.ADMITTED
    assert len(queue.calls) == 2


def _look_candidate(
    candidate_id: str,
    url: str,
    state: CandidateState,
    viewers: int,
    *,
    job_id: str | None = None,
    discovered_at: datetime = _NOW,
    kind: CandidateKind = CandidateKind.LIVE,
) -> Candidate:
    return Candidate(
        id=candidate_id,
        platform=Platform.TWITCH,
        url=url,
        title=f"{candidate_id} stream",
        creator=candidate_id,
        discovered_at=discovered_at,
        viewer_count=viewers,
        state=state,
        kind=kind,
        job_id=job_id,
        language="en",
    )


def _failed_job(job_id: str, url: str) -> Job:
    return Job(
        id=job_id,
        source=url_source(url),
        status=JobStatus.FAILED,
        current_step=CurrentStep.PROBE,
        clips=(),
        error="error: No playable streams found",
    )


def _completed_job(job_id: str, url: str) -> Job:
    return Job(
        id=job_id,
        source=url_source(url),
        status=JobStatus.COMPLETED,
        current_step=CurrentStep.RENDER,
        clips=(Clip(start=0.0, end=60.0, text="hello there", path=Path("out/clip.mp4")),),
        error=None,
    )


def test_a_failed_stream_is_not_replaced_by_the_same_match() -> None:
    title = "Natus Vincere vs. Aurora Gaming - PGL Major Singapore 2026"
    with _open_book() as conn:
        insert_job(conn, _failed_job("pgl-job", "https://www.twitch.tv/pgl"))
        save_candidate(
            conn,
            Candidate(
                id="tw-pgl",
                platform=Platform.TWITCH,
                url="https://www.twitch.tv/pgl",
                title=title,
                creator="PGL",
                discovered_at=_NOW,
                viewer_count=49642,
                state=CandidateState.ADMITTED,
                kind=CandidateKind.LIVE,
                job_id="pgl-job",
                language="en",
            ),
        )
        save_candidate(
            conn,
            Candidate(
                id="yt-pgl",
                platform=Platform.YOUTUBE,
                url="https://www.youtube.com/watch?v=Rca6vZG6coc",
                title=title,
                creator="PGL",
                discovered_at=_NOW,
                viewer_count=58610,
                state=CandidateState.WORTHY,
                kind=CandidateKind.LIVE,
                language="en",
            ),
        )
        save_candidate(
            conn,
            _look_candidate("summit", "https://www.twitch.tv/summit1g", CandidateState.WORTHY, 9937),
        )
    queue = _Queue()
    seated = replace_failed_stream(
        _open_book,
        queue,
        "pgl-job",
        reason="error: No playable streams found",
    )
    assert seated is not None
    assert seated.url == "https://www.twitch.tv/summit1g"


def test_a_failed_stream_with_a_reason_seats_the_fuller_spare() -> None:
    with _open_book() as conn:
        insert_job(conn, _failed_job("gone-job", "https://www.twitch.tv/gone"))
        save_candidate(
            conn,
            _look_candidate(
                "gone",
                "https://www.twitch.tv/gone",
                CandidateState.ADMITTED,
                100,
                job_id="gone-job",
            ),
        )
        save_candidate(
            conn,
            _look_candidate("quiet", "https://www.twitch.tv/quiet", CandidateState.WORTHY, 60),
        )
        save_candidate(
            conn,
            _look_candidate("loud", "https://www.twitch.tv/loud", CandidateState.WORTHY, 400),
        )
    queue = _Queue()
    seated = replace_failed_stream(
        _open_book,
        queue,
        "gone-job",
        reason="error: No playable streams found",
    )
    assert seated is not None
    assert seated.url == "https://www.twitch.tv/loud"
    assert seated.state is CandidateState.ADMITTED
    assert len(queue.calls) == 1
    with _open_book() as conn:
        spare = fetch_candidate(conn, Platform.TWITCH, "https://www.twitch.tv/quiet")
    assert spare is not None
    assert spare.state is CandidateState.WORTHY


def test_a_look_that_already_finished_its_live_seats_is_not_topped_up() -> None:
    with _open_book() as conn:
        for number in range(LIVE_SEATS):
            job_id = f"done-{number}"
            url = f"https://www.twitch.tv/done{number}"
            insert_job(conn, _completed_job(job_id, url))
            save_candidate(
                conn,
                _look_candidate(
                    f"done{number}",
                    url,
                    CandidateState.ADMITTED,
                    100 + number,
                    job_id=job_id,
                ),
            )
        insert_job(conn, _failed_job("extra-fail", "https://www.twitch.tv/extra"))
        save_candidate(
            conn,
            _look_candidate(
                "extra",
                "https://www.twitch.tv/extra",
                CandidateState.ADMITTED,
                50,
                job_id="extra-fail",
            ),
        )
        save_candidate(
            conn,
            _look_candidate("spare", "https://www.twitch.tv/spare", CandidateState.WORTHY, 80),
        )
    queue = _Queue()
    assert (
        replace_failed_stream(
            _open_book,
            queue,
            "extra-fail",
            reason="error: No playable streams found",
        )
        is None
    )
    assert queue.calls == []
    with _open_book() as conn:
        spare = fetch_candidate(conn, Platform.TWITCH, "https://www.twitch.tv/spare")
    assert spare is not None
    assert spare.state is CandidateState.WORTHY


def test_a_failed_vod_is_replaced_by_a_vod() -> None:
    with _open_book() as conn:
        insert_job(conn, _failed_job("vod-job", "https://www.twitch.tv/videos/1"))
        save_candidate(
            conn,
            _look_candidate(
                "vod-gone",
                "https://www.twitch.tv/videos/1",
                CandidateState.ADMITTED,
                100,
                job_id="vod-job",
                kind=CandidateKind.VOD,
            ),
        )
        save_candidate(
            conn,
            _look_candidate("live-spare", "https://www.twitch.tv/loud", CandidateState.WORTHY, 9000),
        )
        save_candidate(
            conn,
            _look_candidate(
                "vod-spare",
                "https://www.twitch.tv/videos/2",
                CandidateState.WORTHY,
                80,
                kind=CandidateKind.VOD,
            ),
        )
    queue = _Queue()
    seated = replace_failed_stream(
        _open_book,
        queue,
        "vod-job",
        reason="error: No playable streams found",
    )
    assert seated is not None
    assert seated.url == "https://www.twitch.tv/videos/2"
    with _open_book() as conn:
        live = fetch_candidate(conn, Platform.TWITCH, "https://www.twitch.tv/loud")
    assert live is not None
    assert live.state is CandidateState.WORTHY


def test_a_job_that_was_not_discovered_is_not_replaced() -> None:
    with _open_book() as conn:
        insert_job(conn, _failed_job("manual-job", "https://www.twitch.tv/typed"))
        save_candidate(
            conn,
            _look_candidate("spare", "https://www.twitch.tv/spare", CandidateState.WORTHY, 80),
        )
    queue = _Queue()
    assert (
        replace_failed_stream(
            _open_book,
            queue,
            "manual-job",
            reason="error: No playable streams found",
        )
        is None
    )
    assert queue.calls == []


def test_an_earlier_look_failure_does_not_top_up_the_latest_look() -> None:
    earlier = _NOW
    later = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    with _open_book() as conn:
        insert_job(conn, _failed_job("old-fail", "https://www.twitch.tv/old"))
        save_candidate(
            conn,
            _look_candidate(
                "old",
                "https://www.twitch.tv/old",
                CandidateState.ADMITTED,
                100,
                job_id="old-fail",
                discovered_at=earlier,
            ),
        )
        save_candidate(
            conn,
            _look_candidate(
                "fresh",
                "https://www.twitch.tv/fresh",
                CandidateState.WORTHY,
                200,
                discovered_at=later,
            ),
        )
        save_candidate(
            conn,
            _look_candidate(
                "spare",
                "https://www.twitch.tv/spare",
                CandidateState.WORTHY,
                80,
                discovered_at=later,
            ),
        )
    queue = _Queue()
    assert (
        replace_failed_stream(
            _open_book,
            queue,
            "old-fail",
            reason="error: No playable streams found",
        )
        is None
    )
    assert queue.calls == []


def test_a_failure_without_a_reason_does_not_seat_anyone() -> None:
    with _open_book() as conn:
        insert_job(conn, _failed_job("gone-job", "https://www.twitch.tv/gone"))
        save_candidate(
            conn,
            _look_candidate(
                "gone",
                "https://www.twitch.tv/gone",
                CandidateState.ADMITTED,
                100,
                job_id="gone-job",
            ),
        )
        save_candidate(
            conn,
            _look_candidate("loud", "https://www.twitch.tv/loud", CandidateState.WORTHY, 400),
        )
    queue = _Queue()
    assert replace_failed_stream(_open_book, queue, "gone-job", reason="  ") is None
    assert queue.calls == []
