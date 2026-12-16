"""Per-instance channel hashtag allowlists.

`STUDIO_CHANNEL` is gaming, crypto, or misc. Tags are stored without `#`.
Topic tokens may join the listing only when they already sit on this list.
"""

from __future__ import annotations

CHANNELS = frozenset({"gaming", "crypto", "misc"})

# Defaults go on every listing for that channel. The rest is the topic gate.
CHANNEL_DEFAULTS: dict[str, tuple[str, ...]] = {
    "gaming": ("gaming", "twitch", "esports"),
    "crypto": ("crypto", "bitcoin", "trading"),
    "misc": ("clip", "stream", "justchatting"),
}

CHANNEL_ALLOWLISTS: dict[str, frozenset[str]] = {
    "gaming": frozenset(
        {
            *CHANNEL_DEFAULTS["gaming"],
            "clutch",
            "comeback",
            "tournament",
            "fps",
            "highlight",
            "gameplay",
        }
    ),
    "crypto": frozenset(
        {
            *CHANNEL_DEFAULTS["crypto"],
            "ethereum",
            "market",
            "altcoin",
            "defi",
            "chart",
        }
    ),
    "misc": frozenset(
        {
            *CHANNEL_DEFAULTS["misc"],
            "reaction",
            "funny",
            "irl",
            "podcast",
            "highlight",
        }
    ),
}

CHANNEL_FOOTERS: dict[str, str] = {
    "gaming": "\n\nClip Farm — gaming desk.",
    "crypto": "\n\nClip Farm — crypto desk.",
    "misc": "\n\nClip Farm — misc desk.",
}

MAX_HASHTAGS = 5


def require_channel(channel: str) -> str:
    key = channel.strip().lower()
    if key not in CHANNELS:
        raise ValueError(f"unknown channel: {channel!r}")
    return key
