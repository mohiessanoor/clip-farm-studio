"""Each listen tile is aligned, then shifted. Grout is dropped by clock."""

import json
from pathlib import Path

from workshop.align import drop_seam_duplicates, shift_words, write_seam_telemetry
from workshop.transcript import Word


def test_a_tile_clock_is_shifted_by_the_slice_origin() -> None:
    words = shift_words((Word(0.0, 0.4, "hello"),), origin=592.0)
    assert words == (Word(592.0, 592.4, "hello"),)


def test_a_word_inside_the_previous_slice_is_dropped() -> None:
    kept = (Word(590.0, 590.4, "hello"),)
    incoming = (
        Word(590.0, 590.4, "hello"),
        Word(600.0, 600.5, "world"),
    )
    kept_out, extra, samples = drop_seam_duplicates(
        kept, incoming, previous_slice=(0.0, 600.0)
    )
    assert extra == (Word(600.0, 600.5, "world"),)
    assert kept_out == kept
    assert samples == ()


def test_a_seam_word_that_differs_only_in_case_or_punctuation_is_the_same_word() -> None:
    kept = (Word(590.0, 590.4, "Hello,"),)
    incoming = (Word(590.0, 590.4, "hello"), Word(600.0, 600.5, "world"))
    _kept_out, extra, samples = drop_seam_duplicates(
        kept, incoming, previous_slice=(0.0, 600.0)
    )
    assert extra == (Word(600.0, 600.5, "world"),)
    assert samples == ()


def test_a_seam_checksum_mismatch_is_dropped_and_recorded() -> None:
    kept = (Word(590.0, 590.4, "hello"),)
    incoming = (Word(590.0, 590.4, "goodbye"), Word(600.0, 600.5, "world"))
    kept_out, extra, samples = drop_seam_duplicates(
        kept, incoming, previous_slice=(0.0, 600.0)
    )
    assert kept_out == kept
    assert extra == (Word(600.0, 600.5, "world"),)
    assert len(samples) == 1
    assert samples[0]["incoming"] == "goodbye"
    assert samples[0]["kept"] == ["hello"]


def test_a_seam_word_with_no_time_overlap_is_a_mismatch_drop() -> None:
    kept = (Word(100.0, 100.4, "earlier"),)
    incoming = (Word(590.0, 590.4, "orphan"),)
    _kept_out, extra, samples = drop_seam_duplicates(
        kept, incoming, previous_slice=(0.0, 600.0)
    )
    assert extra == ()
    assert len(samples) == 1
    assert samples[0]["incoming"] == "orphan"
    assert samples[0]["kept"] == []


def test_seam_mismatches_are_telemetry_and_do_not_fail_align(tmp_path: Path) -> None:
    path = write_seam_telemetry(
        tmp_path,
        mismatch_count=79,
        samples=({"incoming": "goodbye", "kept": ["hello"], "start": 1.0, "end": 1.2},),
    )
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["kind"] == "seam_telemetry"
    assert payload["mismatch_count"] == 79
    assert payload["fails_align"] is False
    assert len(payload["samples"]) == 1
