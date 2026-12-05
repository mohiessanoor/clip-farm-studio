"""Each listen tile is aligned, then shifted. Grout is dropped by clock."""

import pytest

from workshop.align import AlignError, drop_seam_duplicates, shift_words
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
    kept_out, extra = drop_seam_duplicates(kept, incoming, previous_slice=(0.0, 600.0))
    assert extra == (Word(600.0, 600.5, "world"),)
    assert kept_out == kept


def test_a_seam_word_that_differs_only_in_case_or_punctuation_is_the_same_word() -> None:
    kept = (Word(590.0, 590.4, "Hello,"),)
    incoming = (Word(590.0, 590.4, "hello"), Word(600.0, 600.5, "world"))
    _kept_out, extra = drop_seam_duplicates(kept, incoming, previous_slice=(0.0, 600.0))
    assert extra == (Word(600.0, 600.5, "world"),)


def test_a_seam_checksum_mismatch_fails() -> None:
    kept = (Word(590.0, 590.4, "hello"),)
    incoming = (Word(590.0, 590.4, "goodbye"),)
    with pytest.raises(AlignError, match="checksum"):
        drop_seam_duplicates(kept, incoming, previous_slice=(0.0, 600.0))
