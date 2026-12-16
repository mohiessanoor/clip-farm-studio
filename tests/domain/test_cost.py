"""A cost ledger row records one billed call or ear. Unknown units stay None."""

from dataclasses import FrozenInstanceError

import pytest

from domain.cost import CostError, CostRow


def _row(**overrides: object) -> CostRow:
    fields: dict[str, object] = {
        "provider": "workers-ai",
        "model": "@cf/openai/whisper-large-v3-turbo",
        "fixture_id": "fixture-01",
        "job_id": None,
        "billed_units": 10.0,
        "unit_kind": "audio_minute",
        "estimated_usd": 0.00513,
        "wall_seconds": 1.8,
        "http_status": 200,
        "succeeded": True,
    }
    fields.update(overrides)
    return CostRow(**fields)  # type: ignore[arg-type]


def test_cost_row_constructs_and_is_frozen() -> None:
    row = _row()
    assert row.provider == "workers-ai"
    assert row.model == "@cf/openai/whisper-large-v3-turbo"
    assert row.fixture_id == "fixture-01"
    assert row.job_id is None
    assert row.billed_units == 10.0
    assert row.unit_kind == "audio_minute"
    assert row.estimated_usd == 0.00513
    assert row.wall_seconds == 1.8
    assert row.http_status == 200
    assert row.succeeded is True
    with pytest.raises(FrozenInstanceError):
        row.provider = "other"  # type: ignore[misc]


def test_cost_row_accepts_job_id_without_fixture_id() -> None:
    row = _row(fixture_id=None, job_id="job-cost-1")
    assert row.fixture_id is None
    assert row.job_id == "job-cost-1"


def test_unknown_billed_units_and_cost_stay_none_not_zero() -> None:
    row = CostRow(
        provider="gemini",
        model="gemini-2.5-flash",
        fixture_id="fixture-02",
    )
    assert row.billed_units is None
    assert row.billed_units != 0
    assert row.unit_kind is None
    assert row.estimated_usd is None
    assert row.estimated_usd != 0
    assert row.wall_seconds is None


def test_zero_billed_units_is_distinct_from_unknown() -> None:
    row = _row(billed_units=0.0, estimated_usd=0.0, wall_seconds=0.0)
    assert row.billed_units == 0.0
    assert row.billed_units is not None
    assert row.estimated_usd == 0.0
    assert row.wall_seconds == 0.0


@pytest.mark.parametrize("provider", ["", "   "])
def test_empty_provider_is_illegal(provider: str) -> None:
    with pytest.raises(CostError, match="provider"):
        _row(provider=provider)


@pytest.mark.parametrize("model", ["", "   "])
def test_empty_model_is_illegal(model: str) -> None:
    with pytest.raises(CostError, match="model"):
        _row(model=model)


@pytest.mark.parametrize(
    ("fixture_id", "job_id"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        (None, ""),
        (None, "   "),
        ("", ""),
    ],
)
def test_missing_fixture_id_and_job_id_is_illegal(
    fixture_id: str | None, job_id: str | None
) -> None:
    with pytest.raises(CostError):
        _row(fixture_id=fixture_id, job_id=job_id)


def test_negative_billed_units_cost_or_wall_time_is_illegal() -> None:
    with pytest.raises(CostError, match="billed_units"):
        _row(billed_units=-0.1)
    with pytest.raises(CostError, match="estimated_usd"):
        _row(estimated_usd=-0.01)
    with pytest.raises(CostError, match="wall_seconds"):
        _row(wall_seconds=-1.0)


@pytest.mark.parametrize("field", ["billed_units", "estimated_usd", "wall_seconds"])
@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_billed_units_cost_or_wall_time_is_illegal(
    field: str, bad: float
) -> None:
    with pytest.raises(CostError, match=field):
        _row(**{field: bad})
