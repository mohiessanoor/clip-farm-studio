"""Twitch Helix. This provider owns the client. The gateway does not."""

import re
from datetime import datetime, timedelta, timezone

import httpx

from config.credentials import TwitchCredentials
from discovery.errors import DiscoveryError, wire_failed
from discovery.taste import Taste
from discovery.window import SEARCH_HORIZON_HOURS
from domain.candidate import Candidate, CandidateKind, CandidateState, Platform, declared_language

_STREAMS_URL = "https://api.twitch.tv/helix/streams"
_GAMES_URL = "https://api.twitch.tv/helix/games/top"
_VIDEOS_URL = "https://api.twitch.tv/helix/videos"
_PAGE = 20
_TOP = 5
_PAGE_CAP = 5
_DURATION = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")


def fetch_streams(
    creds: TwitchCredentials,
    *,
    now: datetime,
    taste: Taste = Taste(),
    client: httpx.Client | None = None,
) -> tuple[Candidate, ...]:
    """One page of live streams in the tenancy's games.

    Misc defaults to Just Chatting only (no top-game fill). Gaming may mix in the
    day's top Helix games. An empty list asks every live English row. The provider
    builds the client when the caller does not pass one.
    """
    owns_client = client is None
    http = client if client is not None else httpx.Client(timeout=10)
    headers = {
        "Client-Id": creds.client_id,
        "Authorization": f"Bearer {creds.access_token}",
    }
    try:
        try:
            params: dict[str, object] = {"first": _PAGE, "language": "en"}
            game_ids = _resolve_games(http, headers, taste)
            if game_ids:
                params["game_id"] = list(game_ids)
            response = http.get(_STREAMS_URL, params=params, headers=headers)
            if response.status_code != 200:
                raise DiscoveryError(f"twitch streams failed: HTTP {response.status_code}")
            body = response.json()
        except DiscoveryError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise wire_failed("twitch", exc) from None
    finally:
        if owns_client:
            http.close()
    rows = body.get("data") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise DiscoveryError("twitch streams failed: no data")
    found: list[Candidate] = []
    for index, row in enumerate(rows):
        candidate = _candidate(row, now, index)
        if candidate is not None:
            found.append(candidate)
    return tuple(found)


def fetch_vods(
    creds: TwitchCredentials,
    *,
    now: datetime,
    since: datetime | None = None,
    known: frozenset[str] = frozenset(),
    taste: Taste = Taste(),
    client: httpx.Client | None = None,
) -> tuple[Candidate, ...]:
    """Five new archives per game since the previous look.

    Helix will not list popular videos without a category. Misc defaults to Just
    Chatting only. Gaming may mix in the day's top Helix games. An empty list falls
    back to the top category of the day. Helix has no 48-hour period, so the request
    asks for the week and this client drops a video published before `since`. A URL
    already on the book does not take a seat: the next page is read until five new
    archives are found,
    or the list ends. Highlights and uploads are not archives, so they are dropped.
    An archive longer than 8 hours is a 24/7 loop and is dropped unless its channel
    is allowlisted.
    """
    owns_client = client is None
    http = client if client is not None else httpx.Client(timeout=10)
    headers = {
        "Client-Id": creds.client_id,
        "Authorization": f"Bearer {creds.access_token}",
    }
    try:
        try:
            game_ids = _resolve_games(http, headers, taste) or _top_game_ids(http, headers, first=1)
            start = (
                since
                if since is not None
                else now.astimezone(timezone.utc) - timedelta(hours=SEARCH_HORIZON_HOURS)
            )
            found: list[Candidate] = []
            for game_id in game_ids:
                found.extend(_game_archives(http, headers, game_id, now, start, known, taste))
            return tuple(found)
        except DiscoveryError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise wire_failed("twitch", exc) from None
    finally:
        if owns_client:
            http.close()


def _resolve_games(
    http: httpx.Client,
    headers: dict[str, str],
    taste: Taste,
) -> tuple[str, ...]:
    """Named games, plus top Helix games when the tenancy left the default mix on."""
    named = taste.twitch_games
    if taste.twitch_top <= 0:
        return named
    extra: list[str] = []
    for game_id in _top_game_ids(http, headers, first=taste.twitch_top + len(named) + 1):
        if game_id in named or game_id in extra:
            continue
        extra.append(game_id)
        if len(extra) >= taste.twitch_top:
            break
    return named + tuple(extra)


def _top_game_ids(
    http: httpx.Client,
    headers: dict[str, str],
    *,
    first: int,
) -> tuple[str, ...]:
    games = http.get(_GAMES_URL, params={"first": first}, headers=headers)
    if games.status_code != 200:
        raise DiscoveryError(f"twitch games failed: HTTP {games.status_code}")
    return _game_ids(games.json())


def _game_archives(
    http: httpx.Client,
    headers: dict[str, str],
    game_id: str,
    now: datetime,
    start: datetime,
    known: frozenset[str],
    taste: Taste,
) -> list[Candidate]:
    found: list[Candidate] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    for _page in range(_PAGE_CAP):
        params: dict[str, object] = {
            "game_id": game_id,
            "type": "archive",
            "sort": "views",
            "period": "week",
            "language": "en",
            "first": _TOP,
        }
        if cursor is not None:
            params["after"] = cursor
        try:
            videos = http.get(_VIDEOS_URL, params=params, headers=headers)
            if videos.status_code != 200:
                raise DiscoveryError(f"twitch videos failed: HTTP {videos.status_code}")
            body = videos.json()
        except DiscoveryError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise wire_failed("twitch", exc) from None
        rows = body.get("data") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise DiscoveryError("twitch videos failed: no data")
        for row in rows:
            if not isinstance(row, dict):
                continue
            published = _instant(row.get("published_at"))
            if published is None or published < start:
                continue
            candidate = _vod(row, now, published)
            if candidate is None or candidate.url in known:
                continue
            if taste.refuses_loop(candidate.creator, _seconds(row.get("duration"))):
                continue
            found.append(candidate)
            if len(found) == _TOP:
                return found
        pagination = body.get("pagination") if isinstance(body, dict) else None
        raw_cursor = pagination.get("cursor") if isinstance(pagination, dict) else None
        if not isinstance(raw_cursor, str) or not raw_cursor or raw_cursor in seen_cursors:
            break
        seen_cursors.add(raw_cursor)
        cursor = raw_cursor
    return found


def _instant(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        moment = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _seconds(raw: object) -> int | None:
    """Helix writes a length as 3h12m5s. An unreadable length is None."""
    if not isinstance(raw, str):
        return None
    match = _DURATION.match(raw.strip())
    if match is None or not any(match.groups()):
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def _game_ids(body: object) -> tuple[str, ...]:
    rows = body.get("data") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        return ()
    found: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        game_id = row.get("id")
        if isinstance(game_id, str) and game_id.isdigit():
            found.append(game_id)
    return tuple(found)


def _candidate(row: object, now: datetime, index: int) -> Candidate | None:
    if not isinstance(row, dict):
        return None
    login = row.get("user_login")
    if not isinstance(login, str) or not login.replace("_", "").isalnum():
        return None
    title = row.get("title")
    creator = row.get("user_name")
    viewers = row.get("viewer_count")
    if not isinstance(title, str) or not isinstance(creator, str):
        return None
    if isinstance(viewers, bool) or not isinstance(viewers, int) or viewers < 0:
        return None
    title = title.strip()[:140]
    creator = creator.strip()[:100]
    if not title or not creator:
        return None
    return Candidate(
        id=f"twitch-{login}",
        platform=Platform.TWITCH,
        url=f"https://www.twitch.tv/{login}",
        title=title,
        creator=creator,
        discovered_at=now,
        viewer_count=viewers,
        state=CandidateState.FOUND,
        kind=CandidateKind.LIVE,
        language=declared_language(row.get("language")),
        started_at=_instant(row.get("started_at")),
    )


def _vod(row: object, now: datetime, published: datetime) -> Candidate | None:
    if not isinstance(row, dict) or row.get("type") != "archive":
        return None
    video_id = row.get("id")
    title = row.get("title")
    creator = row.get("user_name")
    views = row.get("view_count")
    if not isinstance(video_id, str) or not video_id.isdigit():
        return None
    if not isinstance(title, str) or not isinstance(creator, str):
        return None
    if isinstance(views, bool) or not isinstance(views, int) or views < 0:
        return None
    title = title.strip()[:140]
    creator = creator.strip()[:100]
    if not title or not creator:
        return None
    return Candidate(
        id=f"twitch-vod-{video_id}",
        platform=Platform.TWITCH,
        url=f"https://www.twitch.tv/videos/{video_id}",
        title=title,
        creator=creator,
        discovered_at=now,
        viewer_count=views,
        state=CandidateState.FOUND,
        kind=CandidateKind.VOD,
        language=declared_language(row.get("language")),
        started_at=published,
    )
