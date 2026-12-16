"""One artefact. A clip that cannot be played is not a clip."""

from dataclasses import dataclass
from pathlib import Path


class ClipError(Exception):
    """The clip would be an illegal span."""


_MIN_SECONDS = 50
_MAX_SECONDS = 75


@dataclass(frozen=True)
class Clip:
    start: float
    end: float
    text: str
    path: Path

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ClipError("clip end is not after start")
        duration = self.end - self.start
        if duration < _MIN_SECONDS or duration > _MAX_SECONDS:
            raise ClipError("clip duration is illegal")
        if not self.text.strip():
            raise ClipError("clip text is empty")
