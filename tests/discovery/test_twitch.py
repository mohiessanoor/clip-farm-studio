"""The Twitch provider asks Helix itself. A title in the payload does not create a job."""

from datetime import datetime, timezone

import httpx
import pytest

from config.credentials import TwitchCredentials
from discovery.errors import DiscoveryError
from discovery.taste import Taste
from discovery.twitch import fetch_streams, fetch_vods

_NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
_CREDS = TwitchCredentials(client_id="client-1", access_token="token-secret")
# Gaming mix for Helix top-fill proofs. Misc Taste() defaults to Just Chatting only.
_GAMING = Taste(twitch_games=("509658",), twitch_top=2)


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _top_games_then(handler):
    def wrapped(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith("https://api.twitch.tv/helix/games/top"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "509658", "name": "Just Chatting"},
                        {"id": "21779", "name": "League of Legends"},
                        {"id": "516575", "name": "VALORANT"},
                    ]
                },
            )
        return handler(request)

    return wrapped


def test_a_live_stream_becomes_a_candidate_and_the_token_stays_on_the_request() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["client"] = request.headers["Client-Id"]
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "user_login": "tyrone",
                        "user_name": "Tyrone",
                        "title": "ranked all night",
                        "viewer_count": 1200,
                        "language": "en",
                        "started_at": "2026-12-05T00:00:00Z",
                        "tags": ["do-not-admit-from-this"],
                    }
                ]
            },
        )

    found = fetch_streams(
        _CREDS, now=_NOW, taste=_GAMING, client=_client(_top_games_then(handler))
    )
    assert seen["url"].startswith("https://api.twitch.tv/helix/streams")
    assert httpx.URL(seen["url"]).params["language"] == "en"
    assert httpx.URL(seen["url"]).params.get_list("game_id") == ["509658", "21779", "516575"]
    assert seen["auth"] == "Bearer token-secret"
    assert seen["client"] == "client-1"
    assert len(found) == 1
    assert found[0].url == "https://www.twitch.tv/tyrone"
    assert found[0].viewer_count == 1200
    assert found[0].language == "en"
    assert found[0].started_at == datetime(2026, 12, 5, tzinfo=timezone.utc)
    assert "do-not-admit-from-this" not in repr(found[0])


def test_misc_defaults_ask_just_chatting_only() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "user_login": "tyrone",
                        "user_name": "Tyrone",
                        "title": "just talking",
                        "viewer_count": 1200,
                        "language": "en",
                        "started_at": "2026-12-05T00:00:00Z",
                    }
                ]
            },
        )

    found = fetch_streams(_CREDS, now=_NOW, client=_client(handler))
    assert httpx.URL(seen["url"]).params.get_list("game_id") == ["509658"]
    assert "games/top" not in seen["url"]
    assert len(found) == 1


def test_a_failed_look_names_the_status_and_not_the_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith("https://api.twitch.tv/helix/games/top"):
            return httpx.Response(200, json={"data": [{"id": "21779", "name": "League"}]})
        return httpx.Response(401, json={"message": "token-secret"})

    with pytest.raises(DiscoveryError, match="HTTP 401") as caught:
        fetch_streams(_CREDS, now=_NOW, taste=_GAMING, client=_client(handler))
    assert "token-secret" not in str(caught.value)


def test_a_popular_archive_is_a_vod_and_a_highlight_is_not() -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert url.startswith("https://api.twitch.tv/helix/videos")
        asked.append(request.url.params["game_id"])
        assert request.url.params["type"] == "archive"
        assert request.url.params["sort"] == "views"
        assert request.url.params["period"] == "week"
        assert request.url.params["language"] == "en"
        assert request.url.params["first"] == "5"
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
                        "duration": "3h12m5s",
                        "published_at": "2026-12-04T12:00:00Z",
                    },
                    {
                        "id": "998",
                        "type": "archive",
                        "title": "last week",
                        "user_name": "Tyrone",
                        "view_count": 50000,
                        "language": "en",
                        "duration": "1h0m0s",
                        "published_at": "2026-12-02T00:00:00Z",
                    },
                    {
                        "id": "997",
                        "type": "highlight",
                        "title": "a clip reel",
                        "user_name": "Tyrone",
                        "view_count": 8000,
                        "language": "en",
                        "published_at": "2026-12-04T18:00:00Z",
                    },
                ]
            },
        )

    found = fetch_vods(
        _CREDS, now=_NOW, taste=_GAMING, client=_client(_top_games_then(handler))
    )
    assert asked == ["509658", "21779", "516575"]
    assert [item.url for item in found] == ["https://www.twitch.tv/videos/999"]
    assert found[0].viewer_count == 9000
    assert found[0].started_at == datetime(2026, 12, 4, 12, tzinfo=timezone.utc)


def test_an_eight_hour_loop_is_refused_unless_allowlisted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("https://api.twitch.tv/helix/videos")
        if request.url.params["game_id"] != "509658":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "1",
                        "type": "archive",
                        "title": "24/7 lobby",
                        "user_name": "LoopChannel",
                        "view_count": 9000,
                        "language": "en",
                        "duration": "9h0m0s",
                        "published_at": "2026-12-04T12:00:00Z",
                    },
                    {
                        "id": "2",
                        "type": "archive",
                        "title": "one match",
                        "user_name": "Ada",
                        "view_count": 100,
                        "language": "en",
                        "duration": "1h0m0s",
                        "published_at": "2026-12-04T13:00:00Z",
                    },
                ]
            },
        )

    refused = fetch_vods(
        _CREDS, now=_NOW, taste=_GAMING, client=_client(_top_games_then(handler))
    )
    assert [item.url for item in refused] == ["https://www.twitch.tv/videos/2"]
    allowed = fetch_vods(
        _CREDS,
        now=_NOW,
        taste=Taste(loop_allow=frozenset({"loopchannel"}), twitch_top=0),
        client=_client(handler),
    )
    assert [item.url for item in allowed] == [
        "https://www.twitch.tv/videos/1",
        "https://www.twitch.tv/videos/2",
    ]


def test_vod_pagination_skips_known_urls_until_five_new() -> None:
    pages: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("https://api.twitch.tv/helix/videos")
        if request.url.params["game_id"] != "509658":
            return httpx.Response(200, json={"data": []})
        cursor = request.url.params.get("after")
        pages.append(cursor)
        if cursor is None:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "100",
                            "type": "archive",
                            "title": "known already",
                            "user_name": "Ada",
                            "view_count": 9000,
                            "language": "en",
                            "duration": "1h0m0s",
                            "published_at": "2026-12-04T12:00:00Z",
                        }
                    ],
                    "pagination": {"cursor": "page2"},
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": str(200 + index),
                        "type": "archive",
                        "title": f"fresh {index}",
                        "user_name": f"Creator{index}",
                        "view_count": 1000 - index,
                        "language": "en",
                        "duration": "1h0m0s",
                        "published_at": "2026-12-04T13:00:00Z",
                    }
                    for index in range(5)
                ],
                "pagination": {},
            },
        )

    found = fetch_vods(
        _CREDS,
        now=_NOW,
        taste=Taste(twitch_games=("509658",), twitch_top=0),
        known=frozenset({"https://www.twitch.tv/videos/100"}),
        client=_client(handler),
    )
    assert pages == [None, "page2"]
    assert [item.url for item in found] == [
        f"https://www.twitch.tv/videos/{200 + index}" for index in range(5)
    ]


def test_named_games_skip_the_top_game_lookup() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if "helix/videos" in str(request.url):
            assert request.url.params["game_id"] == "509658"
            return httpx.Response(200, json={"data": []})
        return httpx.Response(500, json={"message": "unexpected"})

    found = fetch_vods(
        _CREDS,
        now=_NOW,
        taste=Taste(twitch_games=("509658",), twitch_top=0),
        client=_client(handler),
    )
    assert found == ()
    assert all("games/top" not in url for url in seen)
