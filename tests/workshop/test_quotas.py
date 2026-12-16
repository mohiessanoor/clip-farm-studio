"""Quota card rates stay aligned with aigateway/QUOTAS.md."""

from pathlib import Path

from aigateway.quotas import (
    SCRIPT_QUOTAS,
    WORKERS_FREE_NEURONS_PER_DAY,
    estimate_script_usd,
    quota_for_ear,
    workers_neurons,
)


def test_quotas_markdown_exists() -> None:
    card = Path("aigateway/QUOTAS.md")
    text = card.read_text(encoding="utf-8")
    assert "10,000 Neurons" in text
    assert "universal-2" in text
    assert "Stage 7" in text


def test_each_script_ear_has_a_quota_row() -> None:
    names = {row.ear for row in SCRIPT_QUOTAS}
    assert "workers-ai whisper-large-v3-turbo" in names
    assert "assemblyai universal-2" in names
    assert WORKERS_FREE_NEURONS_PER_DAY == 10_000


def test_workers_and_assembly_cost_estimates() -> None:
    assert workers_neurons(60.0) == 46.63
    assert estimate_script_usd("workers-ai whisper-large-v3-turbo", 60.0) == 0.000513
    assert estimate_script_usd("assemblyai universal-2", 60.0) == 0.0025
    assert estimate_script_usd("gemini-2.5-flash", 60.0) is None
    assert estimate_script_usd("assemblyai universal-2", None) is None
    assert quota_for_ear("assemblyai universal-2") is not None
