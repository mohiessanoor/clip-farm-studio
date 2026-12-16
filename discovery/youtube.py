"""YouTube Data API. Search finds live videos. videos.list reads the concurrent count.

A popular VOD is a completed broadcast, not the mostPopular chart. The chart mixes
uploads, trailers, and live videos. Completed broadcasts are the VOD list.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

from config.credentials import YouTubeDataCredentials
from discovery.errors import DiscoveryError
from discovery.taste import Taste
from discovery.window import SEARCH_HORIZON_HOURS
from domain.candidate import Candidate, CandidateKind, CandidateState, Platform, declared_language

_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
_PAGE = 20
_TOP = 5
_PAGE_CAP = 5
_IDS_PER_CALL = 50
_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


@dataclass(frozen=True)
class _Video:
    video_id: str
    title: str
    creator: str
    count: int | None
    language: str | None
    started_at: datetime | None
    seconds: int | None = None


def fetch_streams(
    creds: YouTubeDataCredentials,
    *,
    now: datetime,
    taste: Taste = Taste(),
    client: httpx.Client | None = None,
) -> tuple[Candidate, ...]:
    """One page of live videos per tenancy category. The key stays on the query string."""
    owns_client = client is None
    http = client if client is not None else httpx.Client(timeout=10)
    try:
        found = _read(http, creds.api_key, taste)
    finally:
        if owns_client:
            http.close()
    return _candidates(found, now, CandidateKind.LIVE)


def fetch_vods(
    creds: YouTubeDataCredentials,
    *,
    now: datetime,
    since: datetime | None = None,
    known: frozenset[str] = frozenset(),
    taste: Taste = Taste(),
    client: httpx.Client | None = None,
) -> tuple[Candidate, ...]:
    """Five new completed broadcasts per category since the previous look, most watched first.

    The window is at most the search horizon. A video already on the book does not
    take a seat: the next search page is read until five new videos are found, or the
    list ends. Search does not return a view count, so each page's new ids are
    read again for statistics and length. A video longer than 8 hours is a 24/7
    loop and is dropped unless its channel is allowlisted.
    """
    owns_client = client is None
    http = client if client is not None else httpx.Client(timeout=10)
    try:
        found = _read_vods(http, creds.api_key, now, since, known, taste)
    finally:
        if owns_client:
            http.close()
    return _candidates(found, now, CandidateKind.VOD)


def _categories(taste: Taste) -> tuple[str | None, ...]:
    return taste.youtube_categories or (None,)


def _read(http: httpx.Client, api_key: str, taste: Taste) -> list[_Video]:
    snippets: dict[str, dict[str, object]] = {}
    for category in _categories(taste):
        params: dict[str, object] = {
            "part": "snippet",
            "type": "video",
            "eventType": "live",
            "relevanceLanguage": "en",
            "maxResults": _PAGE,
            "key": api_key,
        }
        if category is not None:
            params["videoCategoryId"] = category
        search = _get(http, _SEARCH_URL, params)
        items = search.get("items") if isinstance(search, dict) else None
        if not isinstance(items, list):
            raise DiscoveryError("youtube search failed: no items")
        for item in items:
            video_id = _video_id(item)
            snippet = item.get("snippet") if isinstance(item, dict) else None
            if video_id is not None and isinstance(snippet, dict):
                snippets.setdefault(video_id, snippet)
    found: list[_Video] = []
    for ids in _chunks(list(snippets)):
        rows = _details(http, api_key, ids, "snippet,liveStreamingDetails")
        for row in rows:
            parsed = _live_video(row)
            if parsed is not None:
                found.append(parsed)
    return found


def _watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def _read_vods(
    http: httpx.Client,
    api_key: str,
    now: datetime,
    since: datetime | None,
    known: frozenset[str],
    taste: Taste,
) -> list[_Video]:
    start = (
        since
        if since is not None
        else now.astimezone(timezone.utc) - timedelta(hours=SEARCH_HORIZON_HOURS)
    )
    published_after = start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    found: dict[str, _Video] = {}
    for category in _categories(taste):
        for video in _category_vods(http, api_key, published_after, category, known, taste):
            found.setdefault(video.video_id, video)
    return list(found.values())


def _category_vods(
    http: httpx.Client,
    api_key: str,
    published_after: str,
    category: str | None,
    known: frozenset[str],
    taste: Taste,
) -> list[_Video]:
    found: list[_Video] = []
    page_token: str | None = None
    seen_tokens: set[str] = set()
    for _page in range(_PAGE_CAP):
        params: dict[str, object] = {
            "part": "snippet",
            "type": "video",
            "eventType": "completed",
            "order": "viewCount",
            "relevanceLanguage": "en",
            "maxResults": _TOP,
            "publishedAfter": published_after,
            "key": api_key,
        }
        if category is not None:
            params["videoCategoryId"] = category
        if page_token is not None:
            params["pageToken"] = page_token
        search = _get(http, _SEARCH_URL, params)
        if not isinstance(search, dict):
            raise DiscoveryError("youtube search failed: no items")
        items = search.get("items")
        if not isinstance(items, list):
            raise DiscoveryError("youtube search failed: no items")
        video_ids = [
            video_id
            for video_id in (_video_id(item) for item in items)
            if video_id is not None and _watch_url(video_id) not in known
        ]
        if video_ids:
            rows = _details(
                http,
                api_key,
                video_ids,
                "snippet,statistics,contentDetails,liveStreamingDetails",
            )
            for row in rows:
                parsed = _vod_video(row)
                if parsed is None or _watch_url(parsed.video_id) in known:
                    continue
                if taste.refuses_loop(parsed.creator, parsed.seconds):
                    continue
                found.append(parsed)
                if len(found) == _TOP:
                    return found
        raw_token = search.get("nextPageToken")
        if not isinstance(raw_token, str) or not raw_token or raw_token in seen_tokens or not items:
            break
        seen_tokens.add(raw_token)
        page_token = raw_token
    return found


def _video_id(item: object) -> str | None:
    if not isinstance(item, dict):
        return None
    identity = item.get("id")
    video_id = identity.get("videoId") if isinstance(identity, dict) else None
    if isinstance(video_id, str) and video_id:
        return video_id
    return None


def _chunks(ids: list[str]) -> Iterator[list[str]]:
    for index in range(0, len(ids), _IDS_PER_CALL):
        yield ids[index : index + _IDS_PER_CALL]


def _details(http: httpx.Client, api_key: str, ids: list[str], part: str) -> list[object]:
    details = _get(http, _VIDEOS_URL, {"part": part, "id": ",".join(ids), "key": api_key})
    rows = details.get("items") if isinstance(details, dict) else None
    if not isinstance(rows, list):
        raise DiscoveryError("youtube videos failed: no items")
    return rows


def _get(http: httpx.Client, url: str, params: dict[str, object]) -> object:
    try:
        response = http.get(url, params=params)
        if response.status_code != 200:
            raise DiscoveryError(f"youtube failed: HTTP {response.status_code}")
        return response.json()
    except DiscoveryError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        from discovery.errors import wire_failed

        raise wire_failed("youtube", exc) from None


def _identity(row: object) -> tuple[str, str, str, dict[str, object]] | None:
    if not isinstance(row, dict):
        return None
    video_id = row.get("id")
    snippet = row.get("snippet")
    if not isinstance(video_id, str) or not video_id or not isinstance(snippet, dict):
        return None
    title = snippet.get("title")
    creator = snippet.get("channelTitle")
    if not isinstance(title, str) or not isinstance(creator, str):
        return None
    title = title.strip()[:140]
    creator = creator.strip()[:100]
    if not title or not creator:
        return None
    return video_id, title, creator, snippet


def _count(raw: object) -> int | None:
    if isinstance(raw, str) and raw.isdigit():
        return int(raw)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        return None
    return raw


def _live_video(row: object) -> _Video | None:
    named = _identity(row)
    if named is None or not isinstance(row, dict):
        return None
    video_id, title, creator, snippet = named
    live = row.get("liveStreamingDetails")
    details = live if isinstance(live, dict) else {}
    return _Video(
        video_id,
        title,
        creator,
        _count(details.get("concurrentViewers")),
        _audio_language(snippet),
        _instant(details.get("actualStartTime")),
    )


def _vod_video(row: object) -> _Video | None:
    named = _identity(row)
    if named is None or not isinstance(row, dict):
        return None
    video_id, title, creator, snippet = named
    statistics = row.get("statistics")
    live = row.get("liveStreamingDetails")
    content = row.get("contentDetails")
    started = _instant(live.get("actualStartTime")) if isinstance(live, dict) else None
    return _Video(
        video_id,
        title,
        creator,
        _count(statistics.get("viewCount")) if isinstance(statistics, dict) else None,
        _audio_language(snippet),
        started or _instant(snippet.get("publishedAt")),
        _seconds(content.get("duration")) if isinstance(content, dict) else None,
    )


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
    """YouTube writes a length as PT1H2M3S, or P1DT2H past a day. Unreadable is None."""
    if not isinstance(raw, str):
        return None
    match = _DURATION.match(raw.strip())
    if match is None or not any(match.groups()):
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _audio_language(snippet: dict[str, object]) -> str | None:
    """The audio language on the video. The title's language is not this field."""
    return declared_language(snippet.get("defaultAudioLanguage"))


def _candidates(rows: list[_Video], now: datetime, kind: CandidateKind) -> tuple[Candidate, ...]:
    return tuple(
        Candidate(
            id=f"youtube-{video.video_id}",
            platform=Platform.YOUTUBE,
            url=_watch_url(video.video_id),
            title=video.title,
            creator=video.creator,
            discovered_at=now,
            viewer_count=video.count,
            state=CandidateState.FOUND,
            kind=kind,
            language=video.language,
            started_at=video.started_at,
        )
        for video in rows
    )
