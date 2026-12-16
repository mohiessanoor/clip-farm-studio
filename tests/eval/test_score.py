"""Stage 7 (intermediate): labelled Recall@5 scoring against frozen decisions.json."""

import ast
import json
import math
import shutil
from pathlib import Path

import pytest

from eval.ingest import DecisionTelemetry
from eval.labels import ClipLabels, LabelError, LabelWindow, load_labels
from eval.score import (
    DEFAULT_IOU_THRESHOLD,
    DEFAULT_TOP_K,
    ScoreError,
    ScoreResult,
    score_decisions,
    score_tray,
    window_iou,
)

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(__file__).resolve().parent / "data"
DECISIONS_FIXTURE = DATA_DIR / "decisions_sample.json"
LABELS_FIXTURE = DATA_DIR / "labels_sample.json"


def _decision(start: float, end: float, score: float = 1.0) -> DecisionTelemetry:
    return DecisionTelemetry(
        start=start,
        end=end,
        text="sample passage",
        cells={"semantic": score, "chat": 0.0, "vision": 0.0},
        score=score,
        chooser="selector",
        reason="sample reason",
    )


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
                modules.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
            modules.add(node.module.split(".")[0])
            for alias in node.names:
                modules.add(f"{node.module}.{alias.name}")
    return modules


# --- window_iou ---


def test_window_iou_exact_half_below_half_disjoint_and_identical() -> None:
    # [0, 60] vs [20, 80]: intersection=40, union=80 -> 0.5
    assert window_iou(0.0, 60.0, 20.0, 80.0) == pytest.approx(0.5)
    # [0, 100] vs [34.2, 134.2]: intersection=65.8, union=134.2 -> ~0.4903
    assert window_iou(0.0, 100.0, 34.2, 134.2) < 0.5
    assert window_iou(0.0, 100.0, 34.2, 134.2) == pytest.approx(65.8 / 134.2)
    # Disjoint and touching
    assert window_iou(0.0, 60.0, 120.0, 180.0) == 0.0
    assert window_iou(0.0, 60.0, 60.0, 120.0) == 0.0
    # Identical
    assert window_iou(10.0, 70.0, 10.0, 70.0) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("a_start", "a_end", "b_start", "b_end"),
    [
        (60.0, 60.0, 0.0, 60.0),
        (70.0, 60.0, 0.0, 60.0),
        (0.0, 60.0, 50.0, 50.0),
        (0.0, 60.0, 60.0, 50.0),
        (-1.0, 60.0, 0.0, 60.0),
        (0.0, math.nan, 0.0, 60.0),
        (0.0, math.inf, 0.0, 60.0),
    ],
)
def test_window_iou_refuses_illegal_spans(
    a_start: float, a_end: float, b_start: float, b_end: float
) -> None:
    with pytest.raises(ScoreError):
        window_iou(a_start, a_end, b_start, b_end)


# --- load_labels ---


def test_load_labels_reads_valid_sample_file() -> None:
    labels = load_labels(LABELS_FIXTURE)

    assert labels == ClipLabels(
        fixture_id="vertical-slice-2b708996",
        windows=(
            LabelWindow(start=0.0, end=60.0),
            LabelWindow(start=300.0, end=360.0),
        ),
    )


def test_load_labels_accepts_empty_windows_list(tmp_path: Path) -> None:
    path = tmp_path / "empty_labels.json"
    path.write_text(
        json.dumps({"kind": "clip_labels", "fixture_id": "fx-empty", "windows": []}),
        encoding="utf-8",
    )

    labels = load_labels(path)

    assert labels == ClipLabels(fixture_id="fx-empty", windows=())


def test_load_labels_raises_named_error_when_file_is_missing(tmp_path: Path) -> None:
    with pytest.raises(LabelError):
        load_labels(tmp_path / "does_not_exist.json")


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "wrong_kind", "fixture_id": "fx-1", "windows": []},
        {"kind": "clip_labels", "fixture_id": "   ", "windows": []},
        {"kind": "clip_labels", "fixture_id": "fx-1", "windows": [{"start": 60.0, "end": 60.0}]},
        {"kind": "clip_labels", "fixture_id": "fx-1", "windows": [{"start": 70.0, "end": 60.0}]},
        {"kind": "clip_labels", "fixture_id": "fx-1", "windows": [{"start": -5.0, "end": 60.0}]},
    ],
)
def test_load_labels_refuses_malformed_or_illegal_label_files(
    tmp_path: Path, payload: dict[str, object]
) -> None:
    path = tmp_path / "bad_labels.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(LabelError):
        load_labels(path)


@pytest.mark.parametrize("bad_end", [math.nan, math.inf])
def test_label_window_refuses_non_finite_clocks(bad_end: float) -> None:
    with pytest.raises(LabelError):
        LabelWindow(start=0.0, end=bad_end)


# --- score_decisions ---


def test_score_decisions_threshold_boundary_half_hits_and_below_half_misses() -> None:
    labels = ClipLabels(
        fixture_id="fx-boundary",
        windows=(LabelWindow(start=0.0, end=60.0),),
    )

    hit = score_decisions(labels, (_decision(20.0, 80.0),))
    assert hit.hits == 1
    assert hit.recall == pytest.approx(1.0)
    assert hit.precision == pytest.approx(1.0)
    assert hit.threshold == pytest.approx(DEFAULT_IOU_THRESHOLD)

    miss = score_decisions(labels, (_decision(21.0, 81.0),))
    # [0, 60] vs [21, 81]: intersection=39, union=81 -> ~0.4815 < 0.5
    assert miss.hits == 0
    assert miss.recall == pytest.approx(0.0)
    assert miss.precision == pytest.approx(0.0)


def test_score_decisions_recall_half_and_full() -> None:
    labels = ClipLabels(
        fixture_id="fx-recall",
        windows=(
            LabelWindow(start=0.0, end=60.0),
            LabelWindow(start=200.0, end=260.0),
        ),
    )

    partial = score_decisions(labels, (_decision(5.0, 65.0), _decision(400.0, 460.0)))
    assert partial.gold_count == 2
    assert partial.kept_count == 2
    assert partial.hits == 1
    assert partial.recall == pytest.approx(0.5)
    assert partial.precision == pytest.approx(0.5)

    full = score_decisions(labels, (_decision(5.0, 65.0), _decision(205.0, 265.0)))
    assert full.hits == 2
    assert full.recall == pytest.approx(1.0)
    assert full.precision == pytest.approx(1.0)


def test_score_decisions_enforces_greedy_one_to_one_matching() -> None:
    # Two gold windows both overlap the same single kept decision with IoU >= 0.5:
    # [0, 60] vs [5, 65] -> 55/65 (~0.846); [10, 70] vs [5, 65] -> 55/65 (~0.846).
    two_gold = ClipLabels(
        fixture_id="fx-1to1-gold",
        windows=(
            LabelWindow(start=0.0, end=60.0),
            LabelWindow(start=10.0, end=70.0),
        ),
    )
    res_gold = score_decisions(two_gold, (_decision(5.0, 65.0),))
    assert res_gold.hits == 1
    assert res_gold.recall == pytest.approx(0.5)
    assert res_gold.precision == pytest.approx(1.0)

    # Two kept decisions both overlap one gold window: still one hit, not two.
    one_gold = ClipLabels(
        fixture_id="fx-1to1-kept",
        windows=(LabelWindow(start=0.0, end=60.0),),
    )
    res_kept = score_decisions(one_gold, (_decision(0.0, 60.0), _decision(5.0, 65.0)))
    assert res_kept.hits == 1
    assert res_kept.recall == pytest.approx(1.0)
    assert res_kept.precision == pytest.approx(0.5)


def test_score_decisions_caps_kept_windows_at_five() -> None:
    assert DEFAULT_TOP_K == 5
    labels = ClipLabels(
        fixture_id="fx-cap5",
        windows=(LabelWindow(start=500.0, end=560.0),),
    )
    six_decisions = (
        _decision(0.0, 60.0),
        _decision(100.0, 160.0),
        _decision(200.0, 260.0),
        _decision(300.0, 360.0),
        _decision(400.0, 460.0),
        _decision(500.0, 560.0),  # 6th slot must be ignored for Recall@5
    )

    result = score_decisions(labels, six_decisions)

    assert result.kept_count == 5
    assert result.hits == 0
    assert result.recall == pytest.approx(0.0)
    assert result.precision == pytest.approx(0.0)


def test_score_decisions_empty_gold_returns_none_recall_not_vacuous_one() -> None:
    empty_labels = ClipLabels(fixture_id="fx-no-gold", windows=())

    result = score_decisions(empty_labels, (_decision(0.0, 60.0),))

    assert result.gold_count == 0
    assert result.kept_count == 1
    assert result.hits == 0
    assert result.recall is None
    assert result.precision == pytest.approx(0.0)


def test_score_decisions_empty_kept_returns_zero_recall_and_none_precision() -> None:
    labels = ClipLabels(
        fixture_id="fx-no-kept",
        windows=(LabelWindow(start=0.0, end=60.0),),
    )

    result = score_decisions(labels, ())

    assert result.gold_count == 1
    assert result.kept_count == 0
    assert result.hits == 0
    assert result.recall == pytest.approx(0.0)
    assert result.precision is None


def test_score_result_to_dict_is_json_diffable() -> None:
    labels = ClipLabels(
        fixture_id="fx-json",
        windows=(LabelWindow(start=0.0, end=60.0),),
    )
    result = score_decisions(labels, (_decision(0.0, 60.0),))
    assert isinstance(result, ScoreResult)

    payload = result.to_dict()
    roundtrip = json.loads(json.dumps(payload))

    assert roundtrip == {
        "fixture_id": "fx-json",
        "gold_count": 1,
        "kept_count": 1,
        "hits": 1,
        "recall": 1.0,
        "precision": 1.0,
        "threshold": 0.5,
    }


# --- score_tray ---


def test_score_tray_scores_frozen_decisions_without_postgres(tmp_path: Path) -> None:
    shutil.copyfile(DECISIONS_FIXTURE, tmp_path / "decisions.json")

    result = score_tray(tmp_path, LABELS_FIXTURE)

    # decisions_sample.json has [0.1, 60.04] and [120.0, 180.0];
    # labels_sample.json has [0.0, 60.0] (hit) and [300.0, 360.0] (miss).
    assert result.fixture_id == "vertical-slice-2b708996"
    assert result.gold_count == 2
    assert result.kept_count == 2
    assert result.hits == 1
    assert result.recall == pytest.approx(0.5)
    assert result.precision == pytest.approx(0.5)


def test_score_tray_raises_named_error_when_labels_or_decisions_missing(
    tmp_path: Path,
) -> None:
    # Missing decisions.json
    with pytest.raises(ScoreError):
        score_tray(tmp_path, LABELS_FIXTURE)

    # Present decisions.json, missing labels
    shutil.copyfile(DECISIONS_FIXTURE, tmp_path / "decisions.json")
    with pytest.raises(LabelError):
        score_tray(tmp_path, tmp_path / "missing_labels.json")


# --- architectural boundaries ---


@pytest.mark.parametrize("filename", ["labels.py", "score.py"])
def test_score_and_labels_respect_eval_boundaries(filename: str) -> None:
    module_path = ROOT / "eval" / filename
    assert module_path.is_file(), f"eval/{filename} must exist"
    modules = _imported_modules(module_path)
    forbidden = {
        "aigateway",
        "aigateway.quotas",
        "workshop",
        "upload",
        "door",
        "rail",
        "psycopg",
        "ledger",
        "httpx",
        "requests",
        "google",
        "openai",
    }
    assert not (modules & forbidden), (
        f"eval/{filename} must not import forbidden modules: {modules & forbidden}"
    )
