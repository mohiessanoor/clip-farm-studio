"""Composition root: paths + remote on argv, then the sync door."""

from __future__ import annotations

from pathlib import Path

import pytest

from domain.library import successful_clips_dir
from sync.__main__ import main


def _listed_clip(root: Path, name: str) -> Path:
    clip_dir = successful_clips_dir(root) / name
    clip_dir.mkdir(parents=True)
    mp4 = clip_dir / f"{name}.mp4"
    mp4.write_bytes(b"clip")
    (clip_dir / "listing.json").write_text(
        '{"title":"t","description":"d","hashtags":[]}\n',
        encoding="utf-8",
    )
    return mp4


def test_missing_remote_or_paths_prints_usage_and_exits_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sync.__main__.envfile.load_env", lambda: None)

    def refuse(*_a: object, **_k: object) -> None:
        raise AssertionError("must not plan or sync on bad argv")

    monkeypatch.setattr("sync.__main__.plan_batch", refuse)
    monkeypatch.setattr("sync.__main__.sync_batch", refuse)

    assert main([]) == 2
    assert main(["--remote"]) == 2
    assert main(["--remote", "host:/srv/"]) == 2
    assert "usage:" in capsys.readouterr().err


def test_sync_cli_plans_and_syncs_with_remote_and_mp4s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sync.__main__.envfile.load_env", lambda: None)
    mp4 = _listed_clip(tmp_path, "clip_00")
    remote = "racknerd:/srv/clip-farm/gaming/"
    seen: dict[str, object] = {}

    def fake_plan(paths: list[Path]):
        seen["paths"] = list(paths)
        from sync.handoff import SyncBatch, SyncItem

        listing = paths[0].parent / "listing.json"
        return SyncBatch(items=(SyncItem(mp4=paths[0], listing=listing),))

    def fake_sync(batch, *, remote: str, runner=None) -> None:
        del runner
        seen["batch"] = batch
        seen["remote"] = remote

    monkeypatch.setattr("sync.__main__.plan_batch", fake_plan)
    monkeypatch.setattr("sync.__main__.sync_batch", fake_sync)

    assert main(["--remote", remote, str(mp4)]) == 0
    assert seen["paths"] == [mp4]
    assert seen["remote"] == remote
    assert seen["batch"].items[0].mp4 == mp4


def test_sync_cli_returns_1_when_door_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sync.__main__.envfile.load_env", lambda: None)
    mp4 = _listed_clip(tmp_path, "clip_01")

    def boom(*_a: object, **_k: object) -> None:
        raise FileNotFoundError("listing.json missing for clip clip_01")

    monkeypatch.setattr("sync.__main__.plan_batch", boom)

    assert main(["--remote", "racknerd:/srv/clip-farm/gaming/", str(mp4)]) == 1
    assert "listing.json missing" in capsys.readouterr().err
