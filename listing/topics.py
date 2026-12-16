"""Mine topic tokens from spoken clip text.

Deterministic and local: tokenize, drop stopwords, keep order of first
appearance. The allowlist gate in ``pack._hashtags`` still decides which
tokens may become hashtags. No ``aigateway``.
"""

from __future__ import annotations

import re

_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)?", re.IGNORECASE)

# Small English closed class. Not a linguistics library — just noise removal.
_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "but",
        "if",
        "then",
        "than",
        "so",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "into",
        "of",
        "on",
        "onto",
        "to",
        "with",
        "without",
        "about",
        "after",
        "before",
        "over",
        "under",
        "up",
        "down",
        "out",
        "off",
        "all",
        "any",
        "some",
        "no",
        "not",
        "only",
        "just",
        "also",
        "too",
        "very",
        "more",
        "most",
        "is",
        "am",
        "are",
        "was",
        "were",
        "be",
        "been",
        "being",
        "do",
        "does",
        "did",
        "have",
        "has",
        "had",
        "can",
        "could",
        "would",
        "should",
        "will",
        "i",
        "me",
        "my",
        "we",
        "our",
        "you",
        "your",
        "he",
        "him",
        "his",
        "she",
        "her",
        "it",
        "its",
        "they",
        "them",
        "their",
        "this",
        "that",
        "these",
        "those",
        "what",
        "when",
        "where",
        "who",
        "how",
        "which",
        "there",
        "here",
        "chat",  # stream filler; not a brand tag unless allowlisted elsewhere
    }
)


def topic_tokens_from_text(text: str) -> tuple[str, ...]:
    """Return lowercased content tokens from spoken text, first-seen order."""
    if not text:
        return ()
    seen: set[str] = set()
    chosen: list[str] = []
    for match in _TOKEN.finditer(text):
        token = match.group(0).lower().lstrip("#")
        if len(token) < 3:
            continue
        if token.isdigit():
            continue
        if token in _STOPWORDS:
            continue
        if token in seen:
            continue
        seen.add(token)
        chosen.append(token)
    return tuple(chosen)
