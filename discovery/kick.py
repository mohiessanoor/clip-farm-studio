"""Kick public API. One page of livestreams. This provider owns the client.

Kick's public API has no VOD list. This module does not call an undocumented
channel-videos path to invent one.
"""

from datetime import datetime, timezone

import httpx

from config.credentials import KickCredentials
from discovery.errors import DiscoveryError, wire_failed
from discovery.taste import Taste
from domain.candidate import Candidate, CandidateKind, CandidateState, Platform, declared_language

_LIVESTREAMS_URL = "https://api.kick.com/public/v2/livestreams"
_PAGE = 20


def fetch_streams(
    creds: KickCredentials,
    *,
    now: datetime,
    taste: Taste = Taste(),
    client: httpx.Client | None = None,
) -> tuple[Candidate, ...]:
    """One page of live channels, oldest first, in the tenancy's categories.

    The default category is Just Chatting (non-gaming half of the mix). An empty
    list asks the whole platform.
    """
    owns_client = client is None
    http = client if client is not None else httpx.Client(timeout=10)
    params: dict[str, object] = {"limit": _PAGE, "language_code": "en"}
    if taste.kick_categories:
        params["category_id"] = list(taste.kick_categories)
    try:
        try:
            response = http.get(
                _LIVESTREAMS_URL,
                params=params,
                headers={"Authorization": f"Bearer {creds.access_token}"},
            )
            if response.status_code != 200:
                raise DiscoveryError(f"kick livestreams failed: HTTP {response.status_code}")
            body = response.json()
        except DiscoveryError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise wire_failed("kick", exc) from None
    finally:
        if owns_client:
            http.close()
    rows = body.get("data") if isinstance(body, dict) else None
    if not isinstance(rows, list):
        raise DiscoveryError("kick livestreams failed: no data")
    found: list[Candidate] = []
    for row in rows:
        candidate = _candidate(row, now)
        if candidate is not None:
            found.append(candidate)
    return tuple(found)


def _candidate(row: object, now: datetime) -> Candidate | None:
    if not isinstance(row, dict):
        return None
    channel = row.get("channel")
    user = row.get("broadcaster_user")
    slug = channel.get("slug") if isinstance(channel, dict) else None
    creator = user.get("username") if isinstance(user, dict) else None
    title = row.get("title")
    viewers = row.get("viewer_count")
    if not isinstance(slug, str) or not slug.replace("-", "").replace("_", "").isalnum():
        return None
    if not isinstance(title, str) or not isinstance(creator, str):
        return None
    if isinstance(viewers, bool) or not isinstance(viewers, int) or viewers < 0:
        return None
    title = title.strip()[:140]
    creator = creator.strip()[:100]
    if not title or not creator:
        return None
    return Candidate(
        id=f"kick-{slug}",
        platform=Platform.KICK,
        url=f"https://kick.com/{slug}",
        title=title,
        creator=creator,
        discovered_at=now,
        viewer_count=viewers,
        state=CandidateState.FOUND,
        kind=CandidateKind.LIVE,
        language=declared_language(row.get("language_code")),
        started_at=_instant(row.get("started_at")),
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
