"""Local description rewrite: prompt, sanitize, fail-open fallback.

The model client is injected. This module does not import a transport.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from listing.channels import CHANNEL_FOOTERS, require_channel

_QWEN_ENABLE_THINKING = False
_QWEN_TEMPERATURE = 0.3
_QWEN_MAX_TOKENS = 80
_QWEN_TIMEOUT_S = 15.0

_MAX_SENTENCES = 2
_MAX_CHARS = 219

_HASHTAG = re.compile(r"#[^\s#]+")
_MARKDOWN = str.maketrans({char: None for char in "*`[]()_"})
_WRAP_QUOTES = set("\"'`")
_META_OPENERS = (
    re.compile(r"^in this clip\b[,:]?\s*", re.IGNORECASE),
    re.compile(r"^watch as\b[,:]?\s*", re.IGNORECASE),
)
_LEADING_PUNCT = re.compile(r"^[,:;]+\s*")


@dataclass(frozen=True)
class DescriptionRewrite:
    description: str
    fallback_used: bool
    latency_ms: float


def sanitize_description(raw: str) -> str:
    text = raw if raw is not None else ""
    text = text.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    text = _strip_emojis(text)
    # Quotes before hashtags: otherwise #clutch" eats the closing wrap quote.
    text = _strip_wrapping_quotes(text.strip())
    text = _HASHTAG.sub("", text)
    text = text.translate(_MARKDOWN)
    text = " ".join(text.split())
    text = _strip_wrapping_quotes(text)
    text = _strip_meta_openers(text)
    text = _first_n_sentences(text, _MAX_SENTENCES)
    text = _limit_length(text)
    return text.strip()


def rewrite_description(spoken, *, reason, channel, qwen_client) -> DescriptionRewrite:
    key = require_channel(channel)
    transcript = spoken if spoken is not None else ""
    reason_text = "" if reason is None else str(reason)
    fallback = transcript + CHANNEL_FOOTERS[key]
    prompt = (
        "Write one or two plain sentences describing this clip.\n"
        f"Transcript: {transcript}\n"
        f"Decision reason: {reason_text}"
    )
    started = time.perf_counter()
    try:
        model_text = qwen_client(
            prompt,
            enable_thinking=_QWEN_ENABLE_THINKING,
            temperature=_QWEN_TEMPERATURE,
            max_tokens=_QWEN_MAX_TOKENS,
            timeout=_QWEN_TIMEOUT_S,
        )
    except (TimeoutError, ConnectionError):
        return DescriptionRewrite(fallback, True, _latency_ms(started))

    elapsed = _latency_ms(started)
    if model_text is None or not str(model_text).strip():
        return DescriptionRewrite(fallback, True, elapsed)
    cleaned = sanitize_description(str(model_text))
    if not cleaned:
        return DescriptionRewrite(fallback, True, elapsed)
    return DescriptionRewrite(cleaned, False, elapsed)


def _latency_ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000.0


def _strip_emojis(text: str) -> str:
    return "".join(char for char in text if not _is_emoji(char))


def _is_emoji(char: str) -> bool:
    code = ord(char)
    return (
        0x1F300 <= code <= 0x1FAFF
        or 0x2600 <= code <= 0x27BF
        or 0x1F1E0 <= code <= 0x1F1FF
        or 0xFE00 <= code <= 0xFE0F
        or code == 0x200D
    )


def _strip_wrapping_quotes(text: str) -> str:
    while len(text) >= 2 and text[0] in _WRAP_QUOTES and text[-1] in _WRAP_QUOTES:
        text = text[1:-1].strip()
    return text


def _strip_meta_openers(text: str) -> str:
    changed = True
    while changed:
        changed = False
        for pattern in _META_OPENERS:
            updated = pattern.sub("", text, count=1)
            if updated != text:
                text = _LEADING_PUNCT.sub("", updated).strip()
                changed = True
    return text


def _first_n_sentences(text: str, limit: int) -> str:
    endings = [match.end() for match in re.finditer(r"[.!?]", text)]
    if len(endings) <= limit:
        return text.strip()
    return text[: endings[limit - 1]].strip()


def _limit_length(text: str) -> str:
    text = text.strip()
    if len(text) < 220:
        return text
    return text[:_MAX_CHARS].rstrip()
