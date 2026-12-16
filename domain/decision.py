"""Why a packed span was kept. The ledger stores this; the selector emits it."""

from dataclasses import dataclass
from enum import Enum

from domain.signal import SignalKind
from domain.span import Span


class Chooser(Enum):
    EVEN = "even"
    SELECTOR = "selector"


@dataclass(frozen=True)
class Decision:
    span: Span
    cells: dict[SignalKind, float]
    score: float
    chooser: Chooser
    # Strongest overlapping semantic passage's why, when the provider gave one.
    reason: str = ""
