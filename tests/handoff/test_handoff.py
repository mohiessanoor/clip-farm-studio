"""Handoff: library placement, listings for publish, rsync with a mocked runner."""

from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path

from domain.library import successful_clips_dir, unsuccessful_clips_dir
from domain.shelf import ScoredClip
from handoff import Winner, run_once

ROOT = Path(__file__).resolve().parents[2]


def _winners(tmp_path: Path, count: int) -> list[Winner]:
    winners: list[Winner] = []
    for i in range(count):
        tray = tmp_path / "out" / f"job{i}"
        tray.mkdir(parents=True)
        mp4 = tray / f"clip_{i}.mp4"
        mp4.write_bytes(b"mp4")
        clip = ScoredClip(path=str(mp4), score=float(10 - i), held=False, stream=f"job{i}")
        winners.append(Winner(clip=clip, text=f"Spoken words {i}.", reason=f"Moment {i}"))
    return winners


class _Runner:
    def __init__(self, returncode: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode

    def __call__(self, argv, **_kwargs):
        self.calls.append(list(argv))
        return subprocess.CompletedProcess(argv, self.returncode, "", "boom" if self.returncode else "")


def _run(tmp_path: Path, winners, runner, **kwargs):
    lib = tmp_path / "lib"
    return lib, run_once(
        root=lib,
        channel="misc",
        remote=kwargs.pop("remote", "racknerd:/clips/"),
        qwen_client=None,
        runner=runner,
        load_winners=lambda: winners,
        **kwargs,
    )


def test_publish_set_is_placed_listed_and_synced(tmp_path: Path) -> None:
    runner = _Runner()
    lib, result = _run(tmp_path, _winners(tmp_path, 7), runner)

    assert (result.placed, result.listed, result.synced, result.errors) == (5, 5, 5, [])
    assert len(runner.calls) == 1
    argv = runner.calls[0]
    assert argv[0] == "rsync" and argv[-1] == "racknerd:/clips/"
    assert len([a for a in argv if a.endswith(".mp4")]) == 5
    assert len([a for a in argv if a.endswith("listing.json")]) == 5
    # sync deletes the laptop copies that landed; the other two are carry (untouched)
    assert not list(successful_clips_dir(lib).rglob("*.mp4"))
    assert len(list(unsuccessful_clips_dir(lib).rglob("*.mp4"))) == 0  # carry, not remove


def test_listing_uses_clip_text_and_decision_reason(tmp_path: Path) -> None:
    lib = tmp_path / "lib"
    captured: list[dict] = []

    def capturing(argv, **_kwargs):
        for path in successful_clips_dir(lib).rglob("listing.json"):
            captured.append(json.loads(path.read_text(encoding="utf-8")))
        return subprocess.CompletedProcess(argv, 0, "", "")

    run_once(
        root=lib, channel="misc", remote="r:/x/", qwen_client=None,
        runner=capturing, load_winners=lambda: _winners(tmp_path, 1),
    )
    assert captured[0]["title"] == "Moment 0"
    assert "Spoken words 0." in captured[0]["description"]


def test_unset_remote_skips_sync_but_keeps_library_and_listing(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("CLIP_FARM_SYNC_REMOTE", raising=False)
    runner = _Runner()
    lib = tmp_path / "lib"
    result = run_once(
        root=lib, channel="misc", qwen_client=None, runner=runner,
        load_winners=lambda: _winners(tmp_path, 2),
    )
    assert runner.calls == []
    assert (result.placed, result.listed, result.synced) == (2, 2, 0)
    assert "CLIP_FARM_SYNC_REMOTE" in result.errors[0]
    assert len(list(successful_clips_dir(lib).rglob("listing.json"))) == 2


def test_remote_is_read_from_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("CLIP_FARM_SYNC_REMOTE", "envhost:/dest/")
    runner = _Runner()
    run_once(
        root=tmp_path / "lib", channel="misc", qwen_client=None, runner=runner,
        load_winners=lambda: _winners(tmp_path, 1),
    )
    assert runner.calls[0][-1] == "envhost:/dest/"


def test_rsync_failure_is_reported_and_keeps_laptop_copies(tmp_path: Path) -> None:
    runner = _Runner(returncode=23)
    lib, result = _run(tmp_path, _winners(tmp_path, 2), runner)

    assert result.synced == 0
    assert "sync failed" in result.errors[0]
    assert len(list(successful_clips_dir(lib).rglob("*.mp4"))) == 2
    # nothing remembered, so the next run tries again
    again = _Runner()
    result = run_once(
        root=lib, channel="misc", remote="r:/x/", qwen_client=None,
        runner=again, load_winners=lambda: _winners_same(tmp_path, 2),
    )
    assert result.synced == 2


def _winners_same(tmp_path: Path, count: int) -> list[Winner]:
    out: list[Winner] = []
    for i in range(count):
        mp4 = tmp_path / "out" / f"job{i}" / f"clip_{i}.mp4"
        clip = ScoredClip(path=str(mp4), score=float(10 - i), held=False, stream=f"job{i}")
        out.append(Winner(clip=clip, text=f"Spoken words {i}.", reason=None))
    return out


def test_synced_clips_are_not_sent_twice(tmp_path: Path) -> None:
    winners = _winners(tmp_path, 3)
    first = _Runner()
    lib, _ = _run(tmp_path, winners, first)
    second = _Runner()
    result = run_once(
        root=lib, channel="misc", remote="r:/x/", qwen_client=None,
        runner=second, load_winners=lambda: winners,
    )
    assert len(first.calls) == 1
    assert second.calls == []
    assert result.synced == 0


def test_unreachable_qwen_is_fail_open(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LOCAL_QWEN_BASE_URL", "http://127.0.0.1:9")
    runner = _Runner()
    lib = tmp_path / "lib"
    result = run_once(
        root=lib, channel="misc", remote="r:/x/", runner=runner,
        load_winners=lambda: _winners(tmp_path, 1),
    )
    assert result.synced == 1 and result.errors == []


def test_handoff_does_not_import_aigateway_upload_or_cadence() -> None:
    forbidden = {"aigateway", "upload", "cadence"}
    for path in (ROOT / "handoff").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                names = {node.module.split(".")[0]}
            else:
                continue
            assert not names & forbidden, f"{path} imports {names & forbidden}"
