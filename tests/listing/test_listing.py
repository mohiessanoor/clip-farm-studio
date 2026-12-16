"""Listing door: title, description, allowlisted hashtags, sibling listing.json, and refusal rules."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from domain.library import successful_clips_dir, unsuccessful_clips_dir
from domain.shelf import ScoredClip, arrange_shelf


def _load_listing_api():
    import listing

    return listing


def test_build_listing_produces_short_trimmed_title_from_clip_text() -> None:
    listing = _load_listing_api()
    spoken = (
        "   Wait until you see what happens in the final ten seconds of this match.   \n"
        "Everyone in chat thought the run was completely over, and then he pulled off the "
        "wildest comeback we have seen all month.   "
    )
    item = listing.build_listing(spoken, channel="gaming")

    assert isinstance(item.title, str)
    assert item.title == item.title.strip()
    assert "\n" not in item.title
    assert 0 < len(item.title) <= 100
    assert len(item.title) < len(spoken.strip())


def test_build_listing_uses_decision_reason_in_title_when_present() -> None:
    listing = _load_listing_api()
    spoken = (
        "So we sat there for twenty minutes waiting for the patch to finish downloading "
        "and then the whole lobby exploded."
    )
    reason = "Last-second clutch comeback stuns chat"

    with_reason = listing.build_listing(spoken, reason=reason, channel="gaming")
    without_reason = listing.build_listing(spoken, reason=None, channel="gaming")

    assert with_reason.title == with_reason.title.strip()
    assert 0 < len(with_reason.title) <= 100
    assert "clutch" in with_reason.title.lower() or "comeback" in with_reason.title.lower()
    assert with_reason.title != without_reason.title


def test_build_listing_description_preserves_spoken_passage_with_optional_fixed_footer() -> None:
    """CR-002 (FR-LISTING-DESC-01/03, INV-LISTING-FALLBACK-01):
    With a local Qwen client, description is the sanitized rewrite (not raw spoken + footer).
    Without a client or on failure, description falls back to spoken passage + fixed channel footer.
    """
    listing = _load_listing_api()
    passage_a = "He tried to explain the trade on stream and immediately got liquidated."
    passage_b = "Nobody expected the market to reverse three minutes after the announcement."

    # 1. Active local Qwen path: uses sanitized rewrite, not raw spoken passage + footer.
    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        assert passage_a in prompt
        return '"In this clip, **he** explains a trade and gets liquidated instantly! 🔥 #crypto"'

    rewritten = listing.build_listing(
        passage_a,
        reason="Instant liquidation mid-explanation",
        channel="crypto",
        qwen_client=fake_qwen,
    )
    assert rewritten.description != passage_a
    assert "Clip Farm" not in rewritten.description
    assert "**" not in rewritten.description
    assert "#" not in rewritten.description
    assert "🔥" not in rewritten.description
    assert not rewritten.description.lower().startswith("in this clip")
    assert 0 < len(rewritten.description) < 220

    # 2. Fallback path (no client / local builder): preserves spoken passage + fixed channel footer.
    item_a = listing.build_listing(passage_a, channel="crypto")
    item_b = listing.build_listing(passage_b, channel="crypto")

    assert passage_a in item_a.description
    assert passage_b in item_b.description

    suffix_a = item_a.description.split(passage_a, 1)[1]
    suffix_b = item_b.description.split(passage_b, 1)[1]
    assert suffix_a == suffix_b


def test_build_listing_hashtags_have_no_hash_prefix_and_differ_by_channel() -> None:
    listing = _load_listing_api()
    spoken = "That reaction had the entire stream laughing for five minutes straight."

    gaming = listing.build_listing(spoken, channel="gaming")
    crypto = listing.build_listing(spoken, channel="crypto")
    misc = listing.build_listing(spoken, channel="misc")

    for item in (gaming, crypto, misc):
        assert len(item.hashtags) > 0
        assert all(isinstance(tag, str) and tag and "#" not in tag for tag in item.hashtags)
        assert len(item.hashtags) == len(set(tag.lower() for tag in item.hashtags))

    assert set(gaming.hashtags) != set(crypto.hashtags)


def test_build_listing_rejects_unknown_channel() -> None:
    listing = _load_listing_api()
    with pytest.raises(ValueError):
        listing.build_listing("Some spoken passage.", channel="sports")


def test_build_listing_mines_allowlisted_topic_tokens_from_spoken_script() -> None:
    from listing.channels import MAX_HASHTAGS

    listing = _load_listing_api()
    spoken = (
        "Nobody expected that clutch fps comeback in the tournament highlight after "
        "twenty minutes of quiet gameplay."
    )
    item = listing.build_listing(spoken, channel="gaming")

    lowered = {tag.lower() for tag in item.hashtags}
    assert len(item.hashtags) <= MAX_HASHTAGS
    # Channel defaults fill first; remaining slots come from the script.
    assert "gaming" in lowered
    assert "twitch" in lowered
    assert "esports" in lowered
    assert lowered & {"clutch", "fps", "comeback", "tournament", "highlight", "gameplay"}
    assert all("#" not in tag for tag in item.hashtags)


def test_build_listing_never_invents_hashtags_outside_channel_allowlist() -> None:
    listing = _load_listing_api()
    rogue_tokens = (
        "totally_invented_xyz_tag",
        "#free_money_scam",
        "viral_hack_9999",
        "unapprovedtopic",
    )
    item = listing.build_listing(
        "He talked about totally_invented_xyz_tag and viral_hack_9999 on stream.",
        channel="misc",
        topic_tokens=rogue_tokens,
    )

    lowered = {tag.lower() for tag in item.hashtags}
    for rogue in rogue_tokens:
        cleaned = rogue.lstrip("#").lower()
        assert cleaned not in lowered


def test_build_listing_caps_topic_hashtags_and_strips_hash_prefixes() -> None:
    listing = _load_listing_api()
    many_tokens = tuple(f"#topic{i}" for i in range(50))
    item = listing.build_listing(
        "Big gaming tournament moment with an insane clutch finish.",
        channel="gaming",
        topic_tokens=many_tokens,
    )

    assert all("#" not in tag for tag in item.hashtags)
    assert len(item.hashtags) <= 5


def test_build_listing_caps_hashtags_when_allowlisted_topics_exceed_max(monkeypatch: pytest.MonkeyPatch) -> None:
    from listing.channels import CHANNEL_ALLOWLISTS, CHANNEL_DEFAULTS, MAX_HASHTAGS

    listing = _load_listing_api()
    extras = tuple(f"extra{i}" for i in range(MAX_HASHTAGS + 5))
    widened = frozenset({*CHANNEL_DEFAULTS["gaming"], *extras})
    monkeypatch.setitem(CHANNEL_ALLOWLISTS, "gaming", widened)
    assert len(widened) > MAX_HASHTAGS

    item = listing.build_listing(
        "Allowlist overflow check.",
        channel="gaming",
        topic_tokens=(*extras, "#rogue_not_allowlisted"),
    )

    assert len(item.hashtags) == MAX_HASHTAGS
    assert all(tag.lower() in widened for tag in item.hashtags)
    assert "rogue_not_allowlisted" not in item.hashtags


def test_write_listing_writes_sibling_listing_json_beside_successful_mp4(tmp_path: Path) -> None:
    listing = _load_listing_api()
    clip_dir = successful_clips_dir(tmp_path) / "clip_001"
    clip_dir.mkdir(parents=True)
    mp4 = clip_dir / "clip_001.mp4"
    mp4.write_bytes(b"fake-mp4")

    item = listing.build_listing(
        "This is the exact spoken passage from the clip.",
        reason="Sharp punchline lands cleanly",
        channel="misc",
    )
    written = listing.write_listing(mp4, item)

    assert written == clip_dir / "listing.json"
    assert written.is_file()

    payload = json.loads(written.read_text(encoding="utf-8"))
    assert payload["title"] == item.title
    assert payload["description"] == item.description
    assert payload["hashtags"] == list(item.hashtags)
    assert all("#" not in tag for tag in payload["hashtags"])


def test_unsuccessful_clips_get_no_listing(tmp_path: Path) -> None:
    listing = _load_listing_api()
    clips = [ScoredClip(path=f"clip_{i:02d}.mp4", score=float(10 - i), stream=f"s{i}") for i in range(7)]
    shelf = arrange_shelf(clips)
    assert len(shelf.publish) == 5
    assert len(shelf.carry) == 2

    # Extra clip from a stream that already won goes to shelf.remove (unsuccessful).
    with_duplicate = [*clips, ScoredClip(path="clip_dup.mp4", score=1.0, stream="s0")]
    shelf_with_dup = arrange_shelf(with_duplicate)
    assert [c.path for c in shelf_with_dup.remove] == ["clip_dup.mp4"]

    bad_dir = unsuccessful_clips_dir(tmp_path) / "clip_dup"
    bad_dir.mkdir(parents=True)
    bad_mp4 = bad_dir / "clip_dup.mp4"
    bad_mp4.write_bytes(b"fake-mp4")

    item = listing.build_listing("Clip that missed the shelf.", channel="misc")
    with pytest.raises(ValueError):
        listing.write_listing(bad_mp4, item)

    assert not (bad_dir / "listing.json").exists()


@pytest.mark.parametrize("folder", ["unsuccessful", "UNSUCCESSFUL"])
def test_write_listing_refuses_dotdot_path_into_unsuccessful_library(tmp_path: Path, folder: str) -> None:
    listing = _load_listing_api()
    # The real clip lives under unsuccessful, but the path is spelled via a successful dir and "..".
    bad_dir = unsuccessful_clips_dir(tmp_path).parent / folder / "clip_sneak"
    bad_dir.mkdir(parents=True)
    (bad_dir / "clip_sneak.mp4").write_bytes(b"fake-mp4")
    decoy = successful_clips_dir(tmp_path) / "clip_decoy"
    decoy.mkdir(parents=True)

    sneaky = decoy / ".." / ".." / folder / "clip_sneak" / "clip_sneak.mp4"
    # Unresolved, "clips" and "unsuccessful" are never adjacent in .parts.
    assert ("clips", folder) not in list(zip(sneaky.parts, sneaky.parts[1:]))

    item = listing.build_listing("Sneaky clip.", channel="misc")
    with pytest.raises(ValueError):
        listing.write_listing(sneaky, item)

    assert not (bad_dir / "listing.json").exists()


def test_require_listing_returns_path_when_present_and_fails_when_missing(tmp_path: Path) -> None:
    listing = _load_listing_api()
    clip_dir = successful_clips_dir(tmp_path) / "clip_002"
    clip_dir.mkdir(parents=True)
    mp4 = clip_dir / "clip_002.mp4"
    mp4.write_bytes(b"fake-mp4")

    with pytest.raises(FileNotFoundError) as exc_info:
        listing.require_listing(mp4)
    assert "clip_002" in str(exc_info.value)

    item = listing.build_listing("Spoken line for clip two.", channel="misc")
    written = listing.write_listing(mp4, item)
    assert listing.require_listing(mp4) == written


def test_long_spoken_passage_keeps_listing_fields_without_deleting_listing(tmp_path: Path) -> None:
    listing = _load_listing_api()
    long_passage = " ".join(f"sentence-{i} spoken word" for i in range(150))
    assert len(long_passage) > 2500

    clip_dir = successful_clips_dir(tmp_path) / "clip_long"
    clip_dir.mkdir(parents=True)
    mp4 = clip_dir / "clip_long.mp4"
    mp4.write_bytes(b"fake-mp4")

    item = listing.build_listing(long_passage, channel="misc")
    written = listing.write_listing(mp4, item)

    assert written.is_file()
    assert item.title
    assert long_passage in item.description
    assert len(item.hashtags) > 0
    assert listing.require_listing(mp4) == written
