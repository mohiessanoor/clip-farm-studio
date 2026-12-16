"""The tenancy names its games and categories. Those lists are not secrets."""

import pytest

from discovery.taste import (
    KICK_JUST_CHATTING,
    TWITCH_JUST_CHATTING,
    Taste,
    TasteError,
    YOUTUBE_COMEDY,
    YOUTUBE_ENTERTAINMENT,
    YOUTUBE_GAMING,
    YOUTUBE_PEOPLE_AND_BLOGS,
    taste_from_environ,
)


def test_taste_reads_comma_separated_ids() -> None:
    taste = taste_from_environ(
        {
            "DISCOVERY_TWITCH_GAMES": f"{TWITCH_JUST_CHATTING}, 21779",
            "DISCOVERY_YOUTUBE_CATEGORIES": f"{YOUTUBE_GAMING},17",
            "DISCOVERY_LOOP_ALLOW": "LofiGirl, 24/7 Chess",
        }
    )
    assert taste.twitch_games == (TWITCH_JUST_CHATTING, "21779")
    assert taste.youtube_categories == (YOUTUBE_GAMING, "17")
    assert taste.loop_allow == frozenset({"lofigirl", "247chess"})


def test_missing_lists_default_to_misc_non_gaming() -> None:
    taste = taste_from_environ({})
    assert taste.twitch_games == (TWITCH_JUST_CHATTING,)
    assert taste.twitch_top == 0
    assert taste.kick_categories == (KICK_JUST_CHATTING,)
    assert taste.youtube_categories == (
        YOUTUBE_ENTERTAINMENT,
        YOUTUBE_COMEDY,
        YOUTUBE_PEOPLE_AND_BLOGS,
    )


def test_gaming_channel_keeps_the_top_game_mix() -> None:
    taste = taste_from_environ({"STUDIO_CHANNEL": "gaming"})
    assert taste.twitch_games == (TWITCH_JUST_CHATTING,)
    assert taste.twitch_top == 2
    assert taste.youtube_categories == (YOUTUBE_GAMING,)


def test_an_empty_twitch_list_asks_every_live_game() -> None:
    taste = taste_from_environ({"DISCOVERY_TWITCH_GAMES": ""})
    assert taste.twitch_games == ()
    assert taste.twitch_top == 0


def test_a_named_twitch_list_turns_off_the_top_fill() -> None:
    taste = taste_from_environ(
        {"DISCOVERY_TWITCH_GAMES": f"{TWITCH_JUST_CHATTING}, 21779"}
    )
    assert taste.twitch_games == (TWITCH_JUST_CHATTING, "21779")
    assert taste.twitch_top == 0


def test_a_non_numeric_id_is_refused() -> None:
    with pytest.raises(TasteError, match="DISCOVERY_TWITCH_GAMES"):
        taste_from_environ({"DISCOVERY_TWITCH_GAMES": "league"})


def test_a_long_vod_is_a_loop_unless_allowlisted() -> None:
    taste = Taste(loop_allow=frozenset({"lofigirl"}))
    assert taste.refuses_loop("Someone", 8 * 60 * 60 + 1)
    assert not taste.refuses_loop("Lofi Girl", 9 * 60 * 60)
    assert not taste.refuses_loop("Someone", 60)
