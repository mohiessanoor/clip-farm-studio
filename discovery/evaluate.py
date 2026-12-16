"""
Policy:

Is this stream worth a job? A title cannot talk its way in. The count and the
platform's declared language are the evidence. English only.

A title can talk its way out. Church services and other religious programming are
not this channel's subject, so a religious word in the title or the creator's
name passes the row — unless the same text is clearly entertainment (comedy,
reaction, podcast, and the like).
"""

import re
from dataclasses import replace

from domain.candidate import Candidate, CandidateState

MIN_VIEWERS = 50

# Whole words only. "God", "Lord", "Temple", "Holy", "Christian" and "Mass" are left
# out on purpose: games, bands and jokes use them. A missed service costs one seat.
_RELIGIOUS = re.compile(
    r"\b("
    r"church|churches|sermon|sermons|worship|pastor|pastors|ministry|ministries|"
    r"prayer|prayers|gospel|bible|scripture|devotional|jesus|christ|"
    r"quran|koran|islam|islamic|mosque|imam|allah|rosary|bhajan|kirtan|"
    r"catholic|apostle|evangelist|revival|tabernacle|cathedral|synagogue|rabbi|"
    r"sunday\s+service|midweek\s+service|holy\s+communion"
    r")\b",
    re.IGNORECASE,
)

# Religious wording stays when the show is framed as entertainment, not a service.
_ENTERTAINMENT = re.compile(
    r"\b("
    r"comedy|comedian|comedians|roast|roasting|reaction|reactions|reacts|reacting|"
    r"podcast|podcasts|interview|interviews|entertainment|parody|sketch|skit|"
    r"standup|stand\-up|improv|variety|commentary|review|reviews|talk\s+show|"
    r"late\s+night|clip\s+show|react\s+channel"
    r")\b",
    re.IGNORECASE,
)


def evaluate(candidate: Candidate) -> Candidate:
    """Judge a freshly found candidate. Any later state is left as it is."""
    if candidate.state is not CandidateState.FOUND:
        return candidate
    worthy = (
        candidate.viewer_count is not None
        and candidate.viewer_count >= MIN_VIEWERS
        and _english(candidate.language)
        and not _religious_without_entertainment(candidate)
    )
    state = CandidateState.WORTHY if worthy else CandidateState.PASSED
    return replace(candidate, state=state)


def _english(language: str | None) -> bool:
    """The primary tag is en. A regional tag such as en-US still counts. A missing tag does not."""
    if not language:
        return False
    primary = language.strip().lower().replace("_", "-").split("-", 1)[0]
    return primary == "en"


def _religious_without_entertainment(candidate: Candidate) -> bool:
    text = f"{candidate.title} {candidate.creator}"
    if _RELIGIOUS.search(text) is None:
        return False
    return _ENTERTAINMENT.search(text) is None
