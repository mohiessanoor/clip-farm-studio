"""Legal clips are packed from transcript clocks. No file is cut here."""

from workshop.spans import legal_spans, spans_to_cut
from workshop.transcript import Word


def _words(*spans: tuple[float, float]) -> tuple[Word, ...]:
    return tuple(Word(start, end, f"w{index}") for index, (start, end) in enumerate(spans))


def test_a_window_lands_as_close_to_a_minute_as_the_words_allow() -> None:
    words = _words(*[(second, second + 10) for second in range(0, 80, 10)])
    spans = legal_spans(words)
    assert [(span.start, span.end) for span in spans] == [(0, 60)]


def test_a_span_shorter_than_25_seconds_is_dropped() -> None:
    spans = legal_spans(_words((0, 10), (10, 20)))
    assert spans == ()


def test_a_span_past_75_seconds_is_not_kept() -> None:
    words = _words((0, 40), (40, 90))
    spans = legal_spans(words)
    assert [(span.start, span.end) for span in spans] == [(0, 40), (40, 90)]


def test_an_equal_distance_keeps_the_earlier_end() -> None:
    spans = legal_spans(_words((0, 50), (50, 70)))
    assert [(span.start, span.end) for span in spans] == [(0, 50)]


def test_ends_are_word_boundaries_and_spans_do_not_overlap() -> None:
    words = _words(*[(second, second + 10) for second in range(0, 120, 10)])
    spans = legal_spans(words)
    ends = {word.end for word in words}
    starts = {word.start for word in words}
    assert spans
    for earlier, later in zip(spans, spans[1:]):
        assert earlier.start in starts
        assert earlier.end in ends
        assert later.start >= earlier.end
    assert spans[-1].start in starts
    assert spans[-1].end in ends


def test_span_text_joins_the_words() -> None:
    spans = legal_spans(_words((0, 30), (30, 60)))
    assert spans[0].text == "w0 w1"


def test_at_most_five_windows_are_cut() -> None:
    words = _words(*[(second, second + 10) for second in range(0, 600, 10)])
    chosen = spans_to_cut(legal_spans(words))
    assert [(span.start, span.end) for span in chosen] == [
        (0, 60),
        (120, 180),
        (240, 300),
        (360, 420),
        (540, 600),
    ]
