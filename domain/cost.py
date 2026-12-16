"""One billed call or ear. Unknown units stay None; they are not zero."""

import math
from dataclasses import dataclass


class CostError(Exception):
    """The cost row would be illegal."""


def _blank(value: str | None) -> bool:
    return value is None or not value.strip()


@dataclass(frozen=True)
class CostRow:
    provider: str
    model: str
    fixture_id: str | None = None
    job_id: str | None = None
    billed_units: float | None = None
    unit_kind: str | None = None
    estimated_usd: float | None = None
    wall_seconds: float | None = None
    http_status: int | None = None
    succeeded: bool | None = None

    def __post_init__(self) -> None:
        if _blank(self.provider):
            raise CostError("provider is required")
        if _blank(self.model):
            raise CostError("model is required")
        if _blank(self.fixture_id) and _blank(self.job_id):
            raise CostError("fixture_id or job_id is required")
        for name in ("billed_units", "estimated_usd", "wall_seconds"):
            value = getattr(self, name)
            if value is None:
                continue
            if not math.isfinite(value):
                raise CostError(f"{name} must be finite")
            if value < 0:
                raise CostError(f"{name} must not be negative")
