"""What this tenancy wants to find. The lists are the tenancy's choice, not a secret."""

import os
from collections.abc import Mapping
from dataclasses import dataclass

from domain.candidate import show_key

# A VOD longer than this is a 24/7 channel's loop, not one show.
LOOP_SECONDS = 8 * 60 * 60

_GAMES = "DISCOVERY_TWITCH_GAMES"
_KICK = "DISCOVERY_KICK_CATEGORIES"
_CATEGORIES = "DISCOVERY_YOUTUBE_CATEGORIES"
_LOOP_ALLOW = "DISCOVERY_LOOP_ALLOW"
_CHANNEL = "STUDIO_CHANNEL"

TWITCH_JUST_CHATTING = "509658"
KICK_JUST_CHATTING = "15"
YOUTUBE_ENTERTAINMENT = "24"
YOUTUBE_COMEDY = "23"
YOUTUBE_PEOPLE_AND_BLOGS = "22"
YOUTUBE_GAMING = "20"

# This instance is the misc channel: non-gaming discovery only.
# No Helix top-game fill (that is the gaming mix).
_MISC_TWITCH_GAMES = (TWITCH_JUST_CHATTING,)
_MISC_TWITCH_TOP = 0
_MISC_KICK_CATEGORIES = (KICK_JUST_CHATTING,)
_MISC_YOUTUBE_CATEGORIES = (
    YOUTUBE_ENTERTAINMENT,
    YOUTUBE_COMEDY,
    YOUTUBE_PEOPLE_AND_BLOGS,
)

# Gaming instance override when STUDIO_CHANNEL=gaming.
_GAMING_TWITCH_GAMES = (TWITCH_JUST_CHATTING,)
_GAMING_TWITCH_TOP = 2
_GAMING_KICK_CATEGORIES = (KICK_JUST_CHATTING,)
_GAMING_YOUTUBE_CATEGORIES = (YOUTUBE_GAMING,)


class TasteError(Exception):
    """A discovery setting is not an id list."""


@dataclass(frozen=True)
class Taste:
    """Twitch game ids, Kick category ids, YouTube category ids, and long-VOD allowlist.

    This instance defaults to misc: Just Chatting on Twitch/Kick, YouTube Entertainment /
    Comedy / People & Blogs, and no top-game fill. Set STUDIO_CHANNEL=gaming for the
    gaming mix, or name the lists in env. An empty env list means the whole platform
    and turns off the Twitch top-game fill. A named Twitch list is used as written.
    """

    twitch_games: tuple[str, ...] = _MISC_TWITCH_GAMES
    twitch_top: int = _MISC_TWITCH_TOP
    kick_categories: tuple[str, ...] = _MISC_KICK_CATEGORIES
    youtube_categories: tuple[str, ...] = _MISC_YOUTUBE_CATEGORIES
    loop_allow: frozenset[str] = frozenset()

    def refuses_loop(self, creator: str, seconds: int | None) -> bool:
        """A VOD past 8 hours from a channel off the allowlist. A missing length is kept."""
        if seconds is None or seconds <= LOOP_SECONDS:
            return False
        return show_key(creator) not in self.loop_allow


def taste_from_environ(environ: Mapping[str, str] | None = None) -> Taste:
    source = os.environ if environ is None else environ
    games = source.get(_GAMES)
    kick = source.get(_KICK)
    categories = source.get(_CATEGORIES)
    defaults = _defaults_for_channel(source.get(_CHANNEL))
    return Taste(
        twitch_games=(
            defaults.twitch_games if games is None else _ids(games, _GAMES)
        ),
        twitch_top=defaults.twitch_top if games is None else 0,
        kick_categories=(
            defaults.kick_categories if kick is None else _ids(kick, _KICK)
        ),
        youtube_categories=(
            defaults.youtube_categories if categories is None else _ids(categories, _CATEGORIES)
        ),
        loop_allow=frozenset(
            key
            for key in (show_key(part) for part in (source.get(_LOOP_ALLOW) or "").split(","))
            if key
        ),
    )


def _defaults_for_channel(raw: str | None) -> Taste:
    channel = (raw or "misc").strip().casefold()
    if channel == "gaming":
        return Taste(
            twitch_games=_GAMING_TWITCH_GAMES,
            twitch_top=_GAMING_TWITCH_TOP,
            kick_categories=_GAMING_KICK_CATEGORIES,
            youtube_categories=_GAMING_YOUTUBE_CATEGORIES,
        )
    # misc (default for this instance) and any other named channel: non-gaming lists.
    return Taste(
        twitch_games=_MISC_TWITCH_GAMES,
        twitch_top=_MISC_TWITCH_TOP,
        kick_categories=_MISC_KICK_CATEGORIES,
        youtube_categories=_MISC_YOUTUBE_CATEGORIES,
    )


def _ids(raw: str | None, name: str) -> tuple[str, ...]:
    if not raw:
        return ()
    found = tuple(part.strip() for part in raw.split(",") if part.strip())
    if any(not part.isdigit() for part in found):
        raise TasteError(f"{name} must be comma-separated numbers")
    return found
