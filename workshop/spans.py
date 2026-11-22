"""Pack transcript words into legal minute-long spans. Nothing is cut here."""

from dataclasses import dataclass

from workshop.transcript import Word

_TARGET_SECONDS = 60
_MIN_SECONDS = 25
_MAX_SECONDS = 75


@dataclass(frozen=True)
class Span:
    start: float
    end: float
    text: str


def legal_spans(words: tuple[Word, ...]) -> tuple[Span, ...]:
    """Walk the words. Each window lands as close to 60 seconds as a word boundary allows.

    A window outside 25 to 75 seconds is dropped. The next window starts after the previous end.
    """
    spans: list[Span] = []
    index = 0
    count = len(words)
    while index < count:
        best: int | None = None
        best_distance: float | None = None
        for end_index in range(index, count):
            duration = words[end_index].end - words[index].start
            if duration > _MAX_SECONDS:
                break
            distance = abs(duration - _TARGET_SECONDS)
            if best_distance is None or distance < best_distance:
                best = end_index
                best_distance = distance
        if best is None:
            index += 1
            continue
        duration = words[best].end - words[index].start
        if duration < _MIN_SECONDS:
            index += 1
            continue
        text = " ".join(word.text for word in words[index : best + 1])
        spans.append(Span(start=words[index].start, end=words[best].end, text=text))
        index = best + 1
    return tuple(spans)


_CLIP_LIMIT = 5


def spans_to_cut(spans: tuple[Span, ...], limit: int = _CLIP_LIMIT) -> tuple[Span, ...]:
    """Keep at most five legal windows, spread from the first to the last.

    There is no score yet, so the five are evenly spaced through the windows.
    """
    if limit < 1 or not spans:
        return ()
    if len(spans) <= limit:
        return spans
    if limit == 1:
        return (spans[0],)
    last = len(spans) - 1
    indexes = [i * last // (limit - 1) for i in range(limit)]
    return tuple(spans[index] for index in indexes)
