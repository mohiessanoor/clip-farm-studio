"""A packed legal window. The selector scores these; it does not invent them."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    start: float
    end: float
    text: str
