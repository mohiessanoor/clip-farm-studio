"""Signal evidence on the timeline. Providers emit this; selector reads it."""

from dataclasses import dataclass, field
from enum import Enum
from math import isfinite


class SignalError(Exception):
    """The signal event would be illegal."""


class SignalKind(Enum):
    SEMANTIC = "semantic"
    CHAT = "chat"
    VISION = "vision"


@dataclass(frozen=True)
class Signal:
    job_id: str
    kind: SignalKind
    start: float
    end: float
    score: float
    metadata: dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.job_id.strip():
            raise SignalError("signal job id is empty")
        if not isfinite(self.start) or not isfinite(self.end):
            raise SignalError("signal window is not finite")
        if self.end <= self.start:
            raise SignalError("signal end is not after start")
        if not isfinite(self.score):
            raise SignalError("signal score is not finite")
        if self.score < 0:
            raise SignalError("signal score is negative")
        if not isinstance(self.metadata, dict):
            raise SignalError("signal metadata is not a dict")


def signal_snapshot(signal: Signal) -> dict[str, object]:
    return {
        "job_id": signal.job_id,
        "kind": signal.kind.value,
        "start": signal.start,
        "end": signal.end,
        "score": signal.score,
        "metadata": signal.metadata,
    }
