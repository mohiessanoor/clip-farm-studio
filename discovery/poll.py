"""One look asks the live lists and the popular-VOD lists, then judges what came back."""

from datetime import datetime, timedelta, timezone

from config.credentials import KickCredentials, TwitchCredentials, YouTubeDataCredentials
from discovery.admit import admit_candidate
from discovery.errors import DiscoveryError
from discovery.evaluate import evaluate
from discovery.kick import fetch_streams as fetch_kick
from discovery.seats import seats_for_look
from discovery.taste import Taste
from discovery.twitch import fetch_streams as fetch_twitch
from discovery.twitch import fetch_vods as fetch_twitch_vods
from discovery.window import SEARCH_HORIZON_HOURS, since_last_batch
from discovery.youtube import fetch_streams as fetch_youtube
from discovery.youtube import fetch_vods as fetch_youtube_vods
from domain.candidate import Candidate, CandidateState
from ledger import known_source_urls, latest_discovered_at, mark_candidate, recent_admitted, save_candidate
from rail.admit import OpenBook


def poll_once(
    twitch: TwitchCredentials,
    youtube: YouTubeDataCredentials,
    kick: KickCredentials,
    open_book: OpenBook,
    queue: object,
    *,
    now: datetime,
    taste: Taste = Taste(),
    clients: dict[str, object] | None = None,
) -> tuple[Candidate, ...]:
    """Ask each list. A failed list is skipped. The other lists are still judged.

    Kick is live only. Its public API does not publish VODs.
    """
    http = clients or {}
    floor = now.astimezone(timezone.utc) - timedelta(hours=SEARCH_HORIZON_HOURS)
    with open_book() as conn:
        since = since_last_batch(now, latest_discovered_at(conn))
        known = known_source_urls(conn)
        taken = recent_admitted(conn, floor)
    found: list[Candidate] = []
    for fetch, creds, name, timed in (
        (fetch_twitch, twitch, "twitch", False),
        (fetch_twitch_vods, twitch, "twitch", True),
        (fetch_youtube, youtube, "youtube", False),
        (fetch_youtube_vods, youtube, "youtube", True),
        (fetch_kick, kick, "kick", False),
    ):
        try:
            if timed:
                found.extend(
                    fetch(
                        creds,
                        now=now,
                        since=since,
                        known=known,
                        taste=taste,
                        client=http.get(name),
                    )
                )
            else:
                found.extend(fetch(creds, now=now, taste=taste, client=http.get(name)))
        except DiscoveryError:
            continue
    judged: list[Candidate] = []
    fresh: list[Candidate] = []
    seen: set[str] = set()
    for item in found:
        if item.url in seen:
            continue
        seen.add(item.url)
        with open_book() as conn:
            stored = save_candidate(conn, item, reopen_admitted_before=floor)
        if stored.state is not CandidateState.FOUND:
            judged.append(stored)
            continue
        decision = evaluate(stored)
        with open_book() as conn:
            mark_candidate(conn, decision)
        judged.append(decision)
        fresh.append(decision)
    chosen = {item.id for item in seats_for_look(fresh, taken=taken)}
    seated: list[Candidate] = []
    for decision in judged:
        if decision.id in chosen:
            decision = admit_candidate(open_book, queue, decision)
        seated.append(decision)
    return tuple(seated)
