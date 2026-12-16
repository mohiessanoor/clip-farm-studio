"""Copy cook tray telemetry into the cost ledger. Does not reprice."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

from domain.cost import CostError, CostRow
from ledger.cost import save_cost_rows

Connection = psycopg.Connection[Any]


@dataclass(frozen=True)
class SeamTelemetry:
    mismatch_count: int
    fails_align: bool
    samples: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class DecisionTelemetry:
    start: float
    end: float
    text: str
    cells: dict[str, float]
    score: float
    chooser: str
    reason: str


@dataclass(frozen=True)
class TrayTelemetry:
    cost_rows: tuple[CostRow, ...]
    seam: SeamTelemetry | None
    decisions: tuple[DecisionTelemetry, ...]



def ingest_script_telemetry(
    conn: Connection,
    path: Path,
    *,
    job_id: str | None = None,
    fixture_id: str | None = None,
) -> tuple[CostRow, ...]:
    if _blank(job_id) and _blank(fixture_id):
        raise CostError("fixture_id or job_id is required")
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("kind") != "script_telemetry":
        raise ValueError("payload is not script_telemetry")
    attempts = payload.get("attempts") or []
    rows = tuple(_row_from_attempt(attempt, job_id=job_id, fixture_id=fixture_id) for attempt in attempts)
    save_cost_rows(conn, rows)
    return rows


def _blank(value: str | None) -> bool:
    return value is None or not str(value).strip()


def _row_from_attempt(
    attempt: dict[str, Any],
    *,
    job_id: str | None,
    fixture_id: str | None,
) -> CostRow:
    role = str(attempt.get("role") or "").strip()
    billed_amount = attempt.get("billed_amount")
    billed_unit = attempt.get("billed_unit")
    estimated = attempt.get("estimated_cost_usd")
    return CostRow(
        provider=str(attempt.get("ear") or ""),
        model=str(attempt.get("model") or ""),
        fixture_id=fixture_id,
        job_id=job_id,
        billed_units=None if billed_amount is None else float(billed_amount),
        unit_kind=None if billed_unit is None else str(billed_unit),
        estimated_usd=None if estimated is None else float(estimated),
        wall_seconds=None,
        http_status=attempt.get("http_status"),
        succeeded=None if not role else role == "success",
    )


def ingest_seam_telemetry(path: Path) -> SeamTelemetry:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("kind") != "seam_telemetry":
        raise ValueError("payload is not seam_telemetry")
    samples = payload.get("samples") or []
    return SeamTelemetry(
        mismatch_count=int(payload.get("mismatch_count") or 0),
        fails_align=bool(payload.get("fails_align")),
        samples=tuple(samples),
    )


def ingest_decisions(path: Path) -> tuple[DecisionTelemetry, ...]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return tuple(_decision_from_payload(item) for item in payload)


def ingest_tray(
    conn: Connection,
    tray: Path,
    *,
    job_id: str | None = None,
    fixture_id: str | None = None,
) -> TrayTelemetry:
    tray_path = Path(tray)
    script_path = tray_path / "script_telemetry.json"
    seam_path = tray_path / "seam_telemetry.json"
    decisions_path = tray_path / "decisions.json"
    cost_rows: tuple[CostRow, ...] = ()
    if script_path.is_file():
        cost_rows = ingest_script_telemetry(
            conn, script_path, job_id=job_id, fixture_id=fixture_id
        )
    seam = ingest_seam_telemetry(seam_path) if seam_path.is_file() else None
    decisions = ingest_decisions(decisions_path) if decisions_path.is_file() else ()
    return TrayTelemetry(cost_rows=cost_rows, seam=seam, decisions=decisions)


def _decision_from_payload(item: dict[str, Any]) -> DecisionTelemetry:
    cells_raw = item.get("cells") or {}
    cells = {str(kind): float(value) for kind, value in cells_raw.items()}
    reason = item.get("reason")
    return DecisionTelemetry(
        start=float(item["start"]),
        end=float(item["end"]),
        text=str(item.get("text") or ""),
        cells=cells,
        score=float(item["score"]),
        chooser=str(item["chooser"]),
        reason="" if reason is None else str(reason),
    )
