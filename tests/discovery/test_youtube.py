"""The Data API is two calls. The key is a query parameter and never an error string."""

from datetime import datetime, timezone

import httpx
import pytest

from config.credentials import YouTubeDataCredentials
from discovery.errors import DiscoveryError
from discovery.taste import Taste
from discovery.youtube import fetch_streams, fetch_vods
from domain.candidate import Platform

_NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
_CREDS = YouTubeDataCredentials(api_key="youtube-secret")
# Single category so the mock stays one search. Misc default Taste() asks 24/23/22.
_ONE_CATEGORY = Taste(youtube_categories=("24",))


def test_a_live_video_keeps_the_concurrent_count() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert "youtube-secret" in url
        if url.startswith("https://www.googleapis.com/youtube/v3/search"):
            assert "eventType=live" in url
            assert request.url.params["relevanceLanguage"] == "en"
            assert request.url.params["videoCategoryId"] == "24"
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": {"videoId": "abcdefghijk"},
                            "snippet": {"title": "ranked", "channelTitle": "Ada"},
                        }
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "abcdefghijk",
                        "snippet": {
                            "title": "ranked",
                            "channelTitle": "Ada",
                            "defaultAudioLanguage": "en",
                        },
                        "liveStreamingDetails": {
                            "concurrentViewers": "40",
                            "actualStartTime": "2026-12-05T00:00:00Z",
                        },
                    }
                ]
            },
        )

    found = fetch_streams(
        _CREDS,
        now=_NOW,
        taste=_ONE_CATEGORY,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert len(found) == 1
    assert found[0].platform is Platform.YOUTUBE
    assert found[0].url == "https://www.youtube.com/watch?v=abcdefghijk"
    assert found[0].viewer_count == 40
    assert found[0].language == "en"
    assert found[0].started_at == datetime(2026, 12, 5, tzinfo=timezone.utc)


def test_a_failed_search_names_the_status_and_not_the_key() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"message": "youtube-secret"}})

    with pytest.raises(DiscoveryError, match="HTTP 403") as caught:
        fetch_streams(
            _CREDS, now=_NOW, client=httpx.Client(transport=httpx.MockTransport(handler))
        )
    assert "youtube-secret" not in str(caught.value)


def test_a_completed_broadcast_keeps_its_view_count() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        assert "youtube-secret" in url
        if url.startswith("https://www.googleapis.com/youtube/v3/search"):
            assert request.url.params["eventType"] == "completed"
            assert request.url.params["order"] == "viewCount"
            assert request.url.params["relevanceLanguage"] == "en"
            assert request.url.params["maxResults"] == "5"
            assert request.url.params["publishedAfter"] == "2026-12-03T00:00:00Z"
            assert request.url.params["videoCategoryId"] == "24"
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": {"videoId": "vodvideoid1"},
                            "snippet": {"title": "the whole stream", "channelTitle": "Ada"},
                        }
                    ]
                },
            )
        assert "contentDetails" in request.url.params["part"]
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "vodvideoid1",
                        "snippet": {
                            "title": "the whole stream",
                            "channelTitle": "Ada",
                            "defaultAudioLanguage": "en-US",
                            "publishedAt": "2026-12-04T12:00:00Z",
                        },
                        "statistics": {"viewCount": "12000"},
                        "contentDetails": {"duration": "PT1H10M"},
                    }
                ]
            },
        )

    found = fetch_vods(
        _CREDS,
        now=_NOW,
        taste=_ONE_CATEGORY,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert len(found) == 1
    assert found[0].url == "https://www.youtube.com/watch?v=vodvideoid1"
    assert found[0].viewer_count == 12000
    assert found[0].language == "en-US"


def test_a_nine_hour_youtube_vod_is_refused_unless_allowlisted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://www.googleapis.com/youtube/v3/search"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": {"videoId": "looooooooop"},
                            "snippet": {"title": "24/7 lobby", "channelTitle": "LoopChannel"},
                        },
                        {
                            "id": {"videoId": "shortvodid1"},
                            "snippet": {"title": "one match", "channelTitle": "Ada"},
                        },
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "looooooooop",
                        "snippet": {
                            "title": "24/7 lobby",
                            "channelTitle": "LoopChannel",
                            "defaultAudioLanguage": "en",
                            "publishedAt": "2026-12-04T12:00:00Z",
                        },
                        "statistics": {"viewCount": "9000"},
                        "contentDetails": {"duration": "PT9H"},
                    },
                    {
                        "id": "shortvodid1",
                        "snippet": {
                            "title": "one match",
                            "channelTitle": "Ada",
                            "defaultAudioLanguage": "en",
                            "publishedAt": "2026-12-04T13:00:00Z",
                        },
                        "statistics": {"viewCount": "100"},
                        "contentDetails": {"duration": "PT1H"},
                    },
                ]
            },
        )

    refused = fetch_vods(
        _CREDS,
        now=_NOW,
        taste=_ONE_CATEGORY,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert [item.url for item in refused] == [
        "https://www.youtube.com/watch?v=shortvodid1"
    ]
    allowed = fetch_vods(
        _CREDS,
        now=_NOW,
        taste=Taste(youtube_categories=("24",), loop_allow=frozenset({"loopchannel"})),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert [item.url for item in allowed] == [
        "https://www.youtube.com/watch?v=looooooooop",
        "https://www.youtube.com/watch?v=shortvodid1",
    ]
