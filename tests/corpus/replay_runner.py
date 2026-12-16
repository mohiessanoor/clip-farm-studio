"""Deterministic replay of JSON fixtures against pure discovery/shelf doors."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Callable
from typing import Any

from discovery.admit import admit_candidate
from discovery.seats import next_spare, seats_for_look
from domain.candidate import (
    Candidate,
    CandidateError,
    CandidateKind,
    CandidateState,
    Platform,
)
from domain.shelf import ScoredClip, arrange_shelf

CORPUS = Path(__file__).resolve().parent
INPUTS = CORPUS / "inputs"
EXPECTED = CORPUS / "expected"

# Volatile fields that may be listed per-fixture under "normalize". No noise. Measure rule not identity.
_APPROVED_NORMALIZE = frozenset({"job_id", "discovered_at"})

ScenarioRunner = Callable[[dict[str, Any]], dict[str, Any]]


def _parse_dt(raw: str | None) -> datetime | None:
    if raw is None:
        return None
    moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _candidate(row: dict[str, Any]) -> Candidate:
    return Candidate(
        id=row["id"],
        platform=Platform(row["platform"]),
        url=row["url"],
        title=row["title"],
        creator=row["creator"],
        discovered_at=_parse_dt(row["discovered_at"]) or datetime(2026, 1, 1, tzinfo=timezone.utc),
        viewer_count=row.get("viewer_count"),
        state=CandidateState(row["state"]),
        kind=CandidateKind(row["kind"]),
        job_id=row.get("job_id"),
        language=row.get("language"),
        started_at=_parse_dt(row.get("started_at")),
    )


def _clip(row: dict[str, Any]) -> ScoredClip:
    return ScoredClip(
        path=row["path"],
        score=float(row["score"]),
        held=bool(row.get("held", False)),
        stream=str(row.get("stream", "")),
    )


def _normalize(payload: Any, fields: list[str]) -> Any:
    unknown = set(fields) - _APPROVED_NORMALIZE
    if unknown:
        raise ValueError(f"unapproved normalize fields: {sorted(unknown)}")
    if isinstance(payload, dict):
        return {
            key: _normalize(value, fields)
            for key, value in payload.items()
            if key not in fields
        }
    if isinstance(payload, list):
        return [_normalize(item, fields) for item in payload]
    return payload


def _run_seats_for_look(data: dict[str, Any]) -> dict[str, Any]:
    candidates = [_candidate(row) for row in data["candidates"]]
    taken = [_candidate(row) for row in data.get("taken", [])]
    seated = seats_for_look(candidates, taken=taken)
    return {"seated_ids": [item.id for item in seated]}


def _run_next_spare(data: dict[str, Any]) -> dict[str, Any]:
    spare = next_spare(
        [_candidate(row) for row in data["spares"]],
        held=[_candidate(row) for row in data.get("held", [])],
        seated=[_candidate(row) for row in data.get("seated", [])],
    )
    return {"spare_id": None if spare is None else spare.id}


def _run_arrange_shelf(data: dict[str, Any]) -> dict[str, Any]:
    shelf = arrange_shelf([_clip(row) for row in data["clips"]])
    return {
        "publish": [item.path for item in shelf.publish],
        "carry": [item.path for item in shelf.carry],
        "remove": [item.path for item in shelf.remove],
    }


def _run_admit_gate(data: dict[str, Any]) -> dict[str, Any]:
    candidate = _candidate(data["candidate"])

    class _BookForbidden:
        def __enter__(self) -> None:
            raise AssertionError("book must not open for admit_gate")

        def __exit__(self, *_exc: object) -> None:
            return None

    try:
        admit_candidate(lambda: _BookForbidden(), object(), candidate)
    except CandidateError as exc:
        return {"refused": True, "error": str(exc)}
    raise AssertionError("admit_gate expected CandidateError")


SCENARIOS: dict[str, ScenarioRunner] = {
    "seats_for_look": _run_seats_for_look,
    "next_spare": _run_next_spare,
    "arrange_shelf": _run_arrange_shelf,
    "admit_gate": _run_admit_gate,
}


def _run_scenario(fixture: dict[str, Any]) -> dict[str, Any]:
    scenario = fixture["scenario"]
    run = SCENARIOS.get(scenario)
    if run is None:
        raise ValueError(f"unknown scenario: {scenario}")
    return run(fixture["input"])


def load_fixture(name: str) -> tuple[dict[str, Any], dict[str, Any]]:
    input_path = INPUTS / f"{name}.json"
    expected_path = EXPECTED / f"{name}.json"
    fixture = json.loads(input_path.read_text(encoding="utf-8"))
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    return fixture, expected


def replay(name: str) -> None:
    """Run one fixture. Never writes expected/. Unexpected diff raises."""
    fixture, expected = load_fixture(name)
    actual = _run_scenario(fixture)
    fields = list(fixture.get("normalize", []))
    left = _normalize(actual, fields)
    right = _normalize(expected["outcome"], fields)
    if left != right:
        raise AssertionError(
            f"replay {name!r} drifted\nactual={json.dumps(left, indent=2, sort_keys=True)}\n"
            f"expected={json.dumps(right, indent=2, sort_keys=True)}"
        )


def fixture_names() -> list[str]:
    return sorted(path.stem for path in INPUTS.glob("*.json"))
