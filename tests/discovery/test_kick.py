"""Kick's public livestream list. The token stays on the header."""

from datetime import datetime, timezone

import httpx
import pytest

from config.credentials import KickCredentials
from discovery.errors import DiscoveryError
from discovery.kick import fetch_streams
from discovery.taste import Taste
from domain.candidate import Platform

_NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
_CREDS = KickCredentials(access_token="kick-secret")


def test_a_livestream_becomes_a_candidate() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("https://api.kick.com/public/v2/livestreams")
        assert request.url.params["language_code"] == "en"
        assert request.url.params.get_list("category_id") == ["15"]
        assert request.headers["Authorization"] == "Bearer kick-secret"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "title": "late night",
                        "viewer_count": 70,
                        "language_code": "en",
                        "tags": ["ignore-me"],
                        "channel": {"slug": "ada-plays"},
                        "broadcaster_user": {"id": 1, "username": "Ada", "profile_picture": ""},
                    }
                ],
                "message": "ok",
                "pagination": {},
            },
        )

    found = fetch_streams(
        _CREDS, now=_NOW, client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    assert len(found) == 1
    assert found[0].platform is Platform.KICK
    assert found[0].url == "https://kick.com/ada-plays"
    assert found[0].viewer_count == 70
    assert found[0].language == "en"
    assert "ignore-me" not in repr(found[0])


def test_an_empty_category_list_asks_every_live_row() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "category_id" not in request.url.params
        return httpx.Response(200, json={"data": [], "message": "ok", "pagination": {}})

    found = fetch_streams(
        _CREDS,
        now=_NOW,
        taste=Taste(kick_categories=()),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert found == ()


def test_a_failed_look_names_the_status_and_not_the_token() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "kick-secret"})

    with pytest.raises(DiscoveryError, match="HTTP 401") as caught:
        fetch_streams(
            _CREDS, now=_NOW, client=httpx.Client(transport=httpx.MockTransport(handler))
        )
    assert "kick-secret" not in str(caught.value)
