"""CR-002 red tests: local Qwen natural-language clip description rewriter.

Bindings:
- FR-LISTING-DESC-01: local Qwen rewrite with raw transcript + decision_reason (not topic tokens),
  injected mockable local client, successful clips only, <= 5 Qwen calls per batch.
- FR-LISTING-DESC-02: enable_thinking=False, temperature=0.3, max_tokens=80, timeout=15s.
- FR-LISTING-DESC-03: deterministic sanitizer strips markdown, hashtags, emojis, line breaks,
  surrounding quotes, and meta-openers; enforces 1-2 plain sentences and < 220 chars.
- INV-LISTING-FALLBACK-01: timeout, connection error, or empty/unusable output fails open to
  the local description builder, sets fallback_used=True, and still writes listing.json.
- Frozen law: clips/unsuccessful/ gets zero listings and zero Qwen calls.
- INV-LISTING-BOUNDARY: architecture/boundaries.yaml records listing -> local_qwen carve-out
  and keeps aigateway banned in listing.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest

from domain.library import successful_clips_dir, unsuccessful_clips_dir

ROOT = Path(__file__).resolve().parents[2]


def _make_clip(base_dir: Path, name: str) -> Path:
    clip_dir = base_dir / name
    clip_dir.mkdir(parents=True, exist_ok=True)
    mp4 = clip_dir / f"{name}.mp4"
    mp4.write_bytes(b"fake-mp4")
    return mp4


# ---------------------------------------------------------------------------
# FR-LISTING-DESC-01 & FR-LISTING-DESC-02: Inputs, constraints, mockable seam
# ---------------------------------------------------------------------------


def test_fr_listing_desc_01_and_02_passes_transcript_reason_and_exact_inference_constraints() -> None:
    """FR-LISTING-DESC-01 & FR-LISTING-DESC-02:
    Invokes injected local Qwen client with raw transcript + decision_reason (NOT topic_tokens),
    and enforces enable_thinking=False, temperature=0.3, max_tokens=80, timeout=15.0.
    """
    import listing

    captured: list[dict[str, Any]] = []

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        captured.append(
            {
                "prompt": prompt,
                "enable_thinking": enable_thinking,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "timeout": timeout,
            }
        )
        return "A last-second clutch play flips the entire match and leaves chat stunned."

    transcript = "Wait until the final ten seconds, he somehow survives with one HP and wins the round."
    decision_reason = "Clutch 1v3 comeback stuns tournament lobby"
    secret_topic_token = "unspoken_hashtag_token_98765"

    item = listing.build_listing(
        transcript,
        reason=decision_reason,
        channel="gaming",
        topic_tokens=(secret_topic_token,),
        qwen_client=fake_qwen,
    )

    assert len(captured) == 1
    call = captured[0]
    assert transcript in call["prompt"]
    assert decision_reason in call["prompt"]
    assert secret_topic_token not in call["prompt"]

    # FR-LISTING-DESC-02 exact inference constraints
    assert call["enable_thinking"] is False
    assert call["temperature"] == pytest.approx(0.3)
    assert call["max_tokens"] == 80
    assert call["timeout"] == pytest.approx(15.0)

    assert item.description == "A last-second clutch play flips the entire match and leaves chat stunned."


def test_fr_listing_desc_01_batch_caps_qwen_invocations_at_five_per_batch(tmp_path: Path) -> None:
    """FR-LISTING-DESC-01: Hard cap of 5 Qwen invocations per batch for successful clips."""
    from listing.pack import BatchClip, write_batch_listings

    calls: list[str] = []

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        calls.append(prompt)
        return f"Clean natural summary number {len(calls)}."

    success_root = successful_clips_dir(tmp_path)
    clips = [
        BatchClip(
            mp4_path=_make_clip(success_root, f"clip_{i:02d}"),
            clip_text=f"Spoken transcript for clip {i} with a big moment.",
            reason=f"Highlight reason {i}",
        )
        for i in range(7)
    ]

    outcome = write_batch_listings(clips, channel="gaming", qwen_client=fake_qwen)

    assert len(calls) == 5
    assert outcome.telemetry.qwen_calls == 5
    assert outcome.telemetry.qwen_successes == 5
    # Clips 6 and 7 must still get listing.json via local fallback without failing the batch.
    assert len(outcome.written) == 7
    assert outcome.telemetry.fallback_used_count == 2
    for path in outcome.written:
        assert path.is_file()
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert set(payload.keys()) == {"title", "description", "hashtags"}


# ---------------------------------------------------------------------------
# FR-LISTING-DESC-03: Deterministic output sanitization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "forbidden_substrings"),
    [
        (
            '"**Insane** `1v4` comeback in the [finals](https://example.com)! 🔥🚀 #gaming #clutch"',
            ["**", "`", "[", "](", "🔥", "🚀", "#gaming", "#clutch", '"'],
        ),
        (
            "In this clip, he breaks down the chart right before the crash.\n\nSecond line here! 😂",
            ["In this clip", "\n", "😂"],
        ),
        (
            "Watch as the streamer reacts to the sudden market reversal. 💀 #crypto #bitcoin",
            ["Watch as", "💀", "#crypto", "#bitcoin"],
        ),
        (
            "'_Nobody_ expected the lobby to freeze at match point.'",
            ["_", "'"],
        ),
    ],
)
def test_fr_listing_desc_03_sanitizer_strips_forbidden_formatting_and_meta_openers(
    raw: str,
    forbidden_substrings: list[str],
) -> None:
    """FR-LISTING-DESC-03: Deterministic sanitizer strips markdown, hashtags, emojis,
    line breaks, surrounding quotes, and meta-openers.
    """
    from listing.description import sanitize_description

    cleaned = sanitize_description(raw)

    assert cleaned
    assert cleaned == cleaned.strip()
    assert len(cleaned) < 220
    for token in forbidden_substrings:
        assert token not in cleaned


def test_fr_listing_desc_03_sanitizer_enforces_max_two_sentences_and_under_220_chars() -> None:
    """FR-LISTING-DESC-03: Enforces 1-2 plain sentences and strictly under 220 characters."""
    from listing.description import sanitize_description

    three_sentences = (
        "The player spots the flank with five seconds left. "
        "He lands two clean headshots to steal the round. "
        "Then the entire arena erupts in disbelief while the casters lose their voices."
    )
    cleaned_sentences = sanitize_description(three_sentences)

    assert 0 < len(cleaned_sentences) < 220
    assert "casters lose their voices" not in cleaned_sentences
    sentence_endings = re.findall(r"[.!?](?:\s|$)", cleaned_sentences)
    assert 1 <= len(sentence_endings) <= 2

    very_long = " ".join(f"word{i}" for i in range(100)) + "."
    cleaned_long = sanitize_description(very_long)
    assert 0 < len(cleaned_long) < 220
    assert "\n" not in cleaned_long


# ---------------------------------------------------------------------------
# INV-LISTING-FALLBACK-01: Fail-open on timeout, connection error, empty output
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "failure_mode",
    ["timeout", "connection", "empty", "whitespace_only", "unusable_noise"],
)
def test_inv_listing_fallback_01_fails_open_to_local_builder_and_logs_telemetry(
    tmp_path: Path,
    failure_mode: str,
) -> None:
    """INV-LISTING-FALLBACK-01: Any timeout, connection error, or empty/unusable response
    falls back deterministically to the local description builder, records fallback_used=True,
    and still writes a valid listing.json.
    """
    from listing.channels import CHANNEL_FOOTERS
    from listing.description import rewrite_description
    from listing.pack import BatchClip, write_batch_listings

    def failing_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        if failure_mode == "timeout":
            raise TimeoutError("local qwen exceeded 15s timeout")
        if failure_mode == "connection":
            raise ConnectionError("local qwen endpoint unreachable")
        if failure_mode == "empty":
            return ""
        if failure_mode == "whitespace_only":
            return "   \n\t  "
        return "#gaming #clutch 🔥😂"

    spoken = "He called the exact play ten seconds before it happened."
    expected_local = spoken + CHANNEL_FOOTERS["gaming"]

    result = rewrite_description(
        spoken,
        reason="Dead-on prediction",
        channel="gaming",
        qwen_client=failing_qwen,
    )
    assert result.fallback_used is True
    assert result.description == expected_local
    assert result.latency_ms >= 0.0

    # Batch write must not fail and must still emit sibling listing.json with exact schema.
    mp4 = _make_clip(successful_clips_dir(tmp_path), "clip_fallback")
    outcome = write_batch_listings(
        [BatchClip(mp4_path=mp4, clip_text=spoken, reason="Dead-on prediction")],
        channel="gaming",
        qwen_client=failing_qwen,
    )

    assert len(outcome.written) == 1
    listing_path = mp4.parent / "listing.json"
    assert listing_path.is_file()
    payload = json.loads(listing_path.read_text(encoding="utf-8"))
    assert set(payload.keys()) == {"title", "description", "hashtags"}
    assert payload["description"] == expected_local
    assert outcome.telemetry.fallback_used_count == 1
    assert outcome.telemetry.per_clip_fallback[mp4.stem] is True


# ---------------------------------------------------------------------------
# Frozen law: unsuccessful clips receive zero listings and zero Qwen calls
# ---------------------------------------------------------------------------


def test_unsuccessful_clips_trigger_zero_qwen_calls_and_zero_listings(tmp_path: Path) -> None:
    """Frozen law: clips/unsuccessful/ gets zero listings and zero Qwen invocations."""
    from listing.pack import BatchClip, write_batch_listings

    called_for: list[str] = []

    def fake_qwen(
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        called_for.append(prompt)
        return "Should only run for successful clips."

    bad_mp4 = _make_clip(unsuccessful_clips_dir(tmp_path), "clip_rejected")
    good_mp4 = _make_clip(successful_clips_dir(tmp_path), "clip_winner")

    outcome = write_batch_listings(
        [
            BatchClip(mp4_path=bad_mp4, clip_text="Rejected clip transcript.", reason="Missed shelf"),
            BatchClip(mp4_path=good_mp4, clip_text="Winner clip transcript.", reason="Made shelf"),
        ],
        channel="misc",
        qwen_client=fake_qwen,
    )

    assert len(called_for) == 1
    assert "Winner clip transcript." in called_for[0]
    assert "Rejected clip transcript." not in called_for[0]
    assert not (bad_mp4.parent / "listing.json").exists()
    assert (good_mp4.parent / "listing.json").is_file()
    assert outcome.written == (good_mp4.parent / "listing.json",)
    assert outcome.telemetry.qwen_calls == 1


# ---------------------------------------------------------------------------
# INV-LISTING-BOUNDARY: architecture/boundaries.yaml carve-out & aigateway ban
# ---------------------------------------------------------------------------


def test_boundaries_yaml_records_listing_local_qwen_carve_out_and_bans_aigateway() -> None:
    """INV-LISTING-BOUNDARY: architecture/boundaries.yaml must declare the narrow
    listing -> local_qwen carve-out while still banning aigateway in listing.
    """
    boundaries_path = ROOT / "architecture" / "boundaries.yaml"
    text = boundaries_path.read_text(encoding="utf-8")

    try:
        import yaml

        data = yaml.safe_load(text)
    except ImportError:
        pytest.fail("PyYAML is required to parse architecture/boundaries.yaml")

    assert isinstance(data, dict)
    assert "listing" in data, "architecture/boundaries.yaml must declare a 'listing' boundary section"
    listing_rules = data["listing"]

    banned = set(listing_rules.get("must_not_import", [])) | set(
        listing_rules.get("banned_modules", [])
    )
    assert "aigateway" in banned, "listing must still explicitly ban aigateway in boundaries.yaml"

    carve_outs = listing_rules.get("carve_outs", [])
    assert carve_outs, "listing must declare the narrow local_qwen carve-out in boundaries.yaml"
    assert any(
        "local_qwen" in str(entry.get("to", "")).lower()
        for entry in carve_outs
        if isinstance(entry, dict)
    ), "listing carve_outs must name local_qwen (not aigateway)"
