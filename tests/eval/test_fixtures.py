"""Stage 7 M4: eval fixture catalog, duration cap, outside-git media, and boundaries."""

import ast
import json
import math
import subprocess
from pathlib import Path

import pytest

from domain.probe import MAX_DURATION_SECONDS
from eval.fixtures import EvalFixture, FixtureError, load_catalog

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = Path(__file__).resolve().parent / "data" / "fixtures_catalog.json"
REAL_SLICE_JOB_ID = "2b7089967ffc4ebab0d13ae19c89d886"
REAL_SLICE_AUDIO = (
    ROOT
    / "out"
    / f"render_vertical_slice_src_{REAL_SLICE_JOB_ID}"
    / "audio.wav"
)


def _write_catalog(catalog_path: Path, fixtures: list[dict[str, object]]) -> Path:
    catalog_path.write_text(
        json.dumps({"fixtures": fixtures}, indent=2),
        encoding="utf-8",
    )
    return catalog_path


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
    return modules


def test_load_catalog_reads_fixtures_with_optional_chat_and_duration(
    tmp_path: Path,
) -> None:
    media_a = tmp_path / "clip_a.mp4"
    chat_a = tmp_path / "clip_a.chat.json"
    media_b = tmp_path / "clip_b.mkv"
    media_a.write_bytes(b"fake-a")
    chat_a.write_text("[]", encoding="utf-8")
    media_b.write_bytes(b"fake-b")

    catalog = _write_catalog(
        tmp_path / "catalog.json",
        [
            {
                "id": "stream-alpha",
                "media_path": "clip_a.mp4",
                "chat_path": "clip_a.chat.json",
                "duration_seconds": 125.5,
            },
            {
                "id": "stream-beta",
                "media_path": str(media_b),
            },
        ],
    )

    loaded = load_catalog(catalog)

    assert isinstance(loaded, tuple)
    assert loaded == (
        EvalFixture(
            id="stream-alpha",
            media_path=media_a.resolve(),
            chat_path=chat_a.resolve(),
            duration_seconds=125.5,
        ),
        EvalFixture(
            id="stream-beta",
            media_path=media_b.resolve(),
            chat_path=None,
            duration_seconds=None,
        ),
    )


def test_load_catalog_accepts_single_fixture_for_ingest_first_path(
    tmp_path: Path,
) -> None:
    media = tmp_path / "single.wav"
    media.write_bytes(b"fake-wav")
    catalog = _write_catalog(
        tmp_path / "catalog.json",
        [{"id": "single-tray", "media_path": "single.wav", "duration_seconds": 70.0}],
    )

    loaded = load_catalog(catalog)

    assert len(loaded) == 1
    assert loaded[0].id == "single-tray"
    assert loaded[0].media_path == media.resolve()


def test_load_real_vertical_slice_catalog_entry() -> None:
    if not REAL_SLICE_AUDIO.is_file():
        pytest.skip(f"real vertical-slice media not present: {REAL_SLICE_AUDIO}")

    loaded = load_catalog(CATALOG_PATH)

    assert len(loaded) == 1
    fixture = loaded[0]
    assert fixture.id == "vertical-slice-2b708996"
    assert fixture.media_path == REAL_SLICE_AUDIO.resolve()
    assert fixture.chat_path is None
    assert fixture.duration_seconds == pytest.approx(70.036678)


def test_load_catalog_strict_raises_fixture_error_on_missing_media(
    tmp_path: Path,
) -> None:
    catalog = _write_catalog(
        tmp_path / "catalog.json",
        [{"id": "missing-clip", "media_path": "does_not_exist.mp4"}],
    )

    with pytest.raises(FixtureError):
        load_catalog(catalog)


def test_load_catalog_strict_raises_fixture_error_on_missing_chat_sidecar(
    tmp_path: Path,
) -> None:
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fake-mp4")
    catalog = _write_catalog(
        tmp_path / "catalog.json",
        [
            {
                "id": "missing-chat",
                "media_path": "clip.mp4",
                "chat_path": "missing.chat.json",
            }
        ],
    )

    with pytest.raises(FixtureError):
        load_catalog(catalog)


def test_load_catalog_skip_missing_omits_absent_media_for_operator_machines(
    tmp_path: Path,
) -> None:
    present = tmp_path / "present.mp4"
    present.write_bytes(b"fake-mp4")
    catalog = _write_catalog(
        tmp_path / "catalog.json",
        [
            {"id": "absent-clip", "media_path": "absent.mp4", "duration_seconds": 60.0},
            {"id": "present-clip", "media_path": "present.mp4", "duration_seconds": 90.0},
        ],
    )

    loaded = load_catalog(catalog, skip_missing=True)

    assert len(loaded) == 1
    assert loaded[0].id == "present-clip"
    assert loaded[0].media_path == present.resolve()


def test_load_catalog_skip_missing_returns_empty_tuple_when_all_media_absent(
    tmp_path: Path,
) -> None:
    catalog = _write_catalog(
        tmp_path / "catalog.json",
        [{"id": "absent-only", "media_path": "absent.mp4"}],
    )

    assert load_catalog(catalog, skip_missing=True) == ()


def test_fixture_accepts_duration_at_four_hour_probe_cap(tmp_path: Path) -> None:
    media = tmp_path / "exact_four_hours.mp4"
    media.write_bytes(b"fake-mp4")
    catalog = _write_catalog(
        tmp_path / "catalog.json",
        [
            {
                "id": "exact-cap",
                "media_path": "exact_four_hours.mp4",
                "duration_seconds": float(MAX_DURATION_SECONDS),
            }
        ],
    )

    loaded = load_catalog(catalog)

    assert len(loaded) == 1
    assert loaded[0].duration_seconds == float(MAX_DURATION_SECONDS)


@pytest.mark.parametrize(
    "bad_duration",
    [
        float(MAX_DURATION_SECONDS + 1),
        float(MAX_DURATION_SECONDS) + 0.01,
        0.0,
        -10.0,
        math.nan,
        math.inf,
    ],
)
def test_fixture_refuses_illegal_duration_without_truncating(
    tmp_path: Path, bad_duration: float
) -> None:
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fake-mp4")

    with pytest.raises(FixtureError):
        EvalFixture(
            id="bad-duration",
            media_path=media,
            duration_seconds=bad_duration,
        )


def test_load_catalog_refuses_duration_over_four_hour_cap_even_when_skip_missing(
    tmp_path: Path,
) -> None:
    catalog = _write_catalog(
        tmp_path / "catalog.json",
        [
            {
                "id": "too-long",
                "media_path": "absent.mp4",
                "duration_seconds": float(MAX_DURATION_SECONDS + 1),
            }
        ],
    )

    with pytest.raises(FixtureError):
        load_catalog(catalog, skip_missing=True)


@pytest.mark.parametrize("entry_media", [None, "", "   "])
def test_load_catalog_refuses_missing_or_blank_media_path_even_when_skip_missing(
    tmp_path: Path, entry_media: str | None
) -> None:
    entry: dict[str, object] = {"id": "no-media"}
    if entry_media is not None:
        entry["media_path"] = entry_media
    catalog = _write_catalog(tmp_path / "catalog.json", [entry])

    with pytest.raises(FixtureError):
        load_catalog(catalog, skip_missing=True)


def test_load_catalog_refuses_empty_fixture_set(tmp_path: Path) -> None:
    catalog = _write_catalog(tmp_path / "empty.json", [])

    with pytest.raises(FixtureError):
        load_catalog(catalog)

    with pytest.raises(FixtureError):
        load_catalog(catalog, skip_missing=True)


def test_load_catalog_refuses_blank_or_duplicate_fixture_ids(tmp_path: Path) -> None:
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fake-mp4")

    blank_catalog = _write_catalog(
        tmp_path / "blank.json",
        [{"id": "   ", "media_path": "clip.mp4"}],
    )
    with pytest.raises(FixtureError):
        load_catalog(blank_catalog)

    dup_catalog = _write_catalog(
        tmp_path / "dup.json",
        [
            {"id": "same-id", "media_path": "clip.mp4"},
            {"id": "same-id", "media_path": "clip.mp4"},
        ],
    )
    with pytest.raises(FixtureError):
        load_catalog(dup_catalog)


def test_gitignore_covers_fixture_media_paths() -> None:
    result = subprocess.run(
        ["git", "check-ignore", "fixtures/sample.mp4", "fixtures/sample.mkv"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    ignored = {line.strip() for line in result.stdout.splitlines() if line.strip()}
    assert result.returncode == 0
    assert "fixtures/sample.mp4" in ignored
    assert "fixtures/sample.mkv" in ignored


def test_load_catalog_refuses_media_inside_git_tracked_tree(tmp_path: Path) -> None:
    tracked_file = ROOT / "README.md"
    assert tracked_file.is_file()
    catalog = _write_catalog(
        tmp_path / "tracked.json",
        [{"id": "tracked-media", "media_path": str(tracked_file)}],
    )

    with pytest.raises(FixtureError):
        load_catalog(catalog)


def test_eval_fixtures_module_respects_architectural_boundaries() -> None:
    fixtures_module = ROOT / "eval" / "fixtures.py"
    assert fixtures_module.is_file(), "eval/fixtures.py must exist"
    modules = _imported_modules(fixtures_module)
    forbidden = {
        "upload",
        "publisher",
        "door",
        "rail",
        "workshop",
        "httpx",
        "requests",
        "google",
        "openai",
    }
    assert not (modules & forbidden), (
        f"eval/fixtures.py must not import forbidden modules: {modules & forbidden}"
    )
