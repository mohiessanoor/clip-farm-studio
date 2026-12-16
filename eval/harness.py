"""Eval harness. Measures a cook or an existing tray. Does not upload."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg

from domain.cost import CostError
from eval.fixtures import EvalFixture, load_catalog
from eval.ingest import TrayTelemetry, ingest_tray
from ledger.eval_reports import save_eval_report

Connection = psycopg.Connection[Any]
STEP_NAMES = ("probe", "script", "align", "select", "cut", "frame")


@dataclass(frozen=True)
class HarnessResult:
    fixture_id: str
    completed: bool
    error: str | None
    clip_count: int
    tray: Path | None
    telemetry: TrayTelemetry | None
    steps: dict[str, dict[str, Any]]
    script_telemetry: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        seam = None
        if self.telemetry is not None and self.telemetry.seam is not None:
            seam = {
                "mismatch_count": self.telemetry.seam.mismatch_count,
                "fails_align": self.telemetry.seam.fails_align,
                "samples": list(self.telemetry.seam.samples),
            }
        decisions: list[dict[str, Any]] = []
        if self.telemetry is not None:
            for item in self.telemetry.decisions:
                decisions.append(
                    {
                        "start": item.start,
                        "end": item.end,
                        "text": item.text,
                        "cells": dict(item.cells),
                        "score": item.score,
                        "chooser": item.chooser,
                        "reason": item.reason,
                    }
                )
        return {
            "fixture_id": self.fixture_id,
            "completed": self.completed,
            "error": self.error,
            "clip_count": self.clip_count,
            "steps": self.steps,
            "seam_telemetry": seam,
            "decisions": decisions,
            "script_telemetry": self.script_telemetry,
        }


def run_harness(
    conn: Connection,
    catalog: tuple[EvalFixture, ...] | Path,
    *,
    cooked_trays: Mapping[str, Path] | None = None,
    cook: Callable[[EvalFixture], Path] | None = None,
) -> tuple[HarnessResult, ...]:
    fixtures = _fixtures(catalog)
    trays = cooked_trays or {}
    return tuple(
        _persist(conn, _run_fixture(conn, fixture, cooked_trays=trays, cook=cook))
        for fixture in fixtures
    )


def _fixtures(catalog: tuple[EvalFixture, ...] | Path) -> tuple[EvalFixture, ...]:
    if isinstance(catalog, Path):
        return load_catalog(catalog)
    return catalog


def _run_fixture(
    conn: Connection,
    fixture: EvalFixture,
    *,
    cooked_trays: Mapping[str, Path],
    cook: Callable[[EvalFixture], Path] | None,
) -> HarnessResult:
    tray = cooked_trays.get(fixture.id)
    if tray is None:
        if cook is None:
            return _failed(fixture.id, "cook is not configured")
        try:
            tray = cook(fixture)
        except Exception as exc:
            return _failed(fixture.id, str(exc) or exc.__class__.__name__)
    if not Path(tray).is_dir():
        return _failed(fixture.id, f"tray is not an existing directory: {tray}")
    try:
        telemetry = ingest_tray(conn, tray, fixture_id=fixture.id)
        script_payload = _read_json(Path(tray) / "script_telemetry.json")
    except (json.JSONDecodeError, ValueError, CostError, KeyError) as exc:
        return _failed(
            fixture.id, f"ingest failed: {exc.__class__.__name__}: {exc}"
        )
    clip_count = len(telemetry.decisions)
    return HarnessResult(
        fixture_id=fixture.id,
        completed=True,
        error=None,
        clip_count=clip_count,
        tray=Path(tray),
        telemetry=telemetry,
        steps=_steps(script_payload),
        script_telemetry=script_payload,
    )


def _persist(conn: Connection, result: HarnessResult) -> HarnessResult:
    save_eval_report(conn, result.to_dict())
    return result


def _failed(fixture_id: str, error: str) -> HarnessResult:
    return HarnessResult(
        fixture_id=fixture_id,
        completed=False,
        error=error,
        clip_count=0,
        tray=None,
        telemetry=None,
        steps=_empty_steps(),
        script_telemetry=None,
    )


def _empty_steps() -> dict[str, dict[str, Any]]:
    steps: dict[str, dict[str, Any]] = {name: {"wall_seconds": None} for name in STEP_NAMES}
    steps["script"] = {"wall_seconds": None, "ear": None, "model": None, "fallback_ran": False}
    return steps


def _steps(script_payload: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    steps = _empty_steps()
    if not script_payload:
        return steps
    tiles: Sequence[dict[str, Any]] = script_payload.get("tiles") or []
    winner = tiles[0] if tiles else {}
    fallback_ran = any(bool(tile.get("fallback")) for tile in tiles)
    steps["script"] = {
        "wall_seconds": None,
        "ear": winner.get("winner"),
        "model": winner.get("model"),
        "fallback_ran": fallback_ran,
    }
    return steps


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else None
