"""Sync door: rsync handoff of publish five (mp4 + listing.json), scrubbed env, and laptop cleanup."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from domain.library import successful_clips_dir, unsuccessful_clips_dir
from domain.shelf import ScoredClip, arrange_shelf
from listing import build_listing, write_listing


def _load_sync_api():
    import sync

    return sync


def _make_listed_clip(base: Path, name: str, *, payload: bytes | None = None) -> tuple[Path, Path]:
    clip_dir = base / name
    clip_dir.mkdir(parents=True, exist_ok=True)
    mp4 = clip_dir / f"{name}.mp4"
    mp4.write_bytes(payload if payload is not None else f"mp4-bytes-{name}".encode("utf-8"))
    item = build_listing(
        f"Spoken highlight passage for {name}.",
        reason=f"Key moment in {name}",
        channel="gaming",
    )
    listing_path = write_listing(mp4, item)
    return mp4, listing_path


def _make_publish_five(tmp_path: Path) -> list[tuple[Path, Path]]:
    root = successful_clips_dir(tmp_path)
    return [_make_listed_clip(root, f"clip_{i:02d}") for i in range(5)]


def test_plan_batch_collects_publish_five_mp4s_and_sibling_listings(tmp_path: Path) -> None:
    sync = _load_sync_api()
    pairs = _make_publish_five(tmp_path)
    mp4s = [mp4 for mp4, _ in pairs]

    batch = sync.plan_batch(mp4s)

    assert len(batch.items) == 5
    assert [item.mp4 for item in batch.items] == mp4s
    assert [item.listing for item in batch.items] == [lst for _, lst in pairs]


def test_plan_batch_refuses_when_any_listing_is_missing(tmp_path: Path) -> None:
    sync = _load_sync_api()
    root = successful_clips_dir(tmp_path)
    pairs = [_make_listed_clip(root, f"clip_{i:02d}") for i in range(4)]

    missing_dir = root / "clip_04"
    missing_dir.mkdir(parents=True)
    missing_mp4 = missing_dir / "clip_04.mp4"
    missing_mp4.write_bytes(b"mp4-without-listing")

    mp4s = [mp4 for mp4, _ in pairs] + [missing_mp4]
    with pytest.raises(FileNotFoundError) as exc_info:
        sync.plan_batch(mp4s)

    assert "clip_04" in str(exc_info.value)


def test_plan_batch_refuses_when_mp4_is_missing(tmp_path: Path) -> None:
    sync = _load_sync_api()
    clip_dir = successful_clips_dir(tmp_path) / "clip_ghost"
    clip_dir.mkdir(parents=True)
    ghost_mp4 = clip_dir / "clip_ghost.mp4"
    (clip_dir / "listing.json").write_text('{"title":"t","description":"d","hashtags":[]}\n', encoding="utf-8")

    with pytest.raises(FileNotFoundError) as exc_info:
        sync.plan_batch([ghost_mp4])

    assert "clip_ghost" in str(exc_info.value)


def test_plan_batch_refuses_unsuccessful_and_duplicate_stream_clips(tmp_path: Path) -> None:
    sync = _load_sync_api()
    clips = [ScoredClip(path=f"clip_{i:02d}.mp4", score=float(10 - i), stream=f"s{i}") for i in range(5)]
    dup = ScoredClip(path="clip_dup.mp4", score=1.0, stream="s0")
    shelf = arrange_shelf([*clips, dup])
    assert [c.path for c in shelf.remove] == ["clip_dup.mp4"]

    bad_dir = unsuccessful_clips_dir(tmp_path) / "clip_dup"
    bad_dir.mkdir(parents=True)
    bad_mp4 = bad_dir / "clip_dup.mp4"
    bad_mp4.write_bytes(b"duplicate-stream-mp4")
    (bad_dir / "listing.json").write_text('{"title":"t","description":"d","hashtags":[]}\n', encoding="utf-8")

    with pytest.raises(ValueError):
        sync.plan_batch([bad_mp4])

    good_mp4, _ = _make_listed_clip(successful_clips_dir(tmp_path), "clip_00")
    with pytest.raises(ValueError):
        sync.plan_batch([good_mp4, good_mp4])


@pytest.mark.parametrize("folder", ["unsuccessful", "UNSUCCESSFUL"])
def test_plan_batch_refuses_dotdot_path_into_unsuccessful_library(tmp_path: Path, folder: str) -> None:
    sync = _load_sync_api()
    bad_dir = unsuccessful_clips_dir(tmp_path).parent / folder / "clip_sneak"
    bad_dir.mkdir(parents=True)
    (bad_dir / "clip_sneak.mp4").write_bytes(b"mp4")
    (bad_dir / "listing.json").write_text('{"title":"t","description":"d","hashtags":[]}\n', encoding="utf-8")
    decoy = successful_clips_dir(tmp_path) / "clip_decoy"
    decoy.mkdir(parents=True)

    sneaky = decoy / ".." / ".." / folder / "clip_sneak" / "clip_sneak.mp4"
    assert ("clips", folder) not in list(zip(sneaky.parts, sneaky.parts[1:]))

    with pytest.raises(ValueError):
        sync.plan_batch([sneaky])


def test_plan_batch_refuses_empty_batch() -> None:
    sync = _load_sync_api()
    with pytest.raises(ValueError):
        sync.plan_batch([])


def test_rsync_argv_builds_argument_list_with_mp4s_listings_and_remote(tmp_path: Path) -> None:
    sync = _load_sync_api()
    from sync.handoff import _rsync_local_path

    pairs = _make_publish_five(tmp_path)
    batch = sync.plan_batch([mp4 for mp4, _ in pairs])
    remote = "racknerd:/srv/clip-farm/gaming/"

    argv = sync.rsync_argv(batch, remote=remote)

    assert isinstance(argv, list)
    assert all(isinstance(part, str) and part for part in argv)
    assert argv[0] == "rsync"
    assert argv[-1] == remote
    for mp4, listing_path in pairs:
        assert f"{_rsync_local_path(mp4.parent.parent)}/./{mp4.parent.name}/{mp4.name}" in argv
        assert (
            f"{_rsync_local_path(listing_path.parent.parent)}/./{listing_path.parent.name}/listing.json"
            in argv
        )
    forbidden_bins = {"sh", "bash", "cmd", "powershell", "ffmpeg", "ffprobe"}
    assert argv[0].lower() not in forbidden_bins
    assert not any(part.lower() in forbidden_bins for part in argv)


def test_rsync_local_path_rewrites_windows_drive_so_msys_rsync_does_not_see_a_remote() -> None:
    from sync.handoff import _rsync_local_path

    assert _rsync_local_path(Path("C:/Users/essan/clip farm videos/clips/successful")) == (
        "/c/Users/essan/clip farm videos/clips/successful"
    )
    assert _rsync_local_path(Path("D:/a/b")) == "/d/a/b"
    assert _rsync_local_path(Path("/tmp/clips/successful")) == "/tmp/clips/successful"
    # A drive-letter source must not keep the colon that rsync reads as host:path.
    spelled = _rsync_local_path(Path("C:/Users/essan/x/./render_one/clip_000.mp4"))
    assert ":" not in spelled
    assert spelled.startswith("/c/")


def test_rsync_argv_namespaces_each_listing_json_by_clip_dir_so_basenames_cannot_collide(tmp_path: Path) -> None:
    sync = _load_sync_api()
    pairs = _make_publish_five(tmp_path)
    batch = sync.plan_batch([mp4 for mp4, _ in pairs])

    argv = sync.rsync_argv(batch, remote="racknerd:/srv/clip-farm/gaming/")

    assert "-aR" in argv  # relative paths: the "/./" anchor decides what is kept remotely
    sources = argv[argv.index("--") + 1 : -1]
    listing_sources = [s for s in sources if s.endswith("/listing.json")]
    assert len(listing_sources) == len(pairs) > 1
    # Every listing.json shares one basename, so each source must differ by its clip dir
    # and carry the "/./<clip_dir>/" anchor; bare sibling paths would flatten and collide.
    remote_paths = []
    for source in listing_sources:
        _, anchor, kept = source.partition("/./")
        assert anchor == "/./", f"listing source lacks /./ anchor: {source}"
        assert kept.count("/") == 1 and kept.endswith("/listing.json"), source
        remote_paths.append(kept)
    assert len(set(remote_paths)) == len(remote_paths)
    assert set(remote_paths) == {f"{lst.parent.name}/listing.json" for _, lst in pairs}


@pytest.mark.parametrize(
    "bad_remote",
    [
        "",
        "   ",
        "s3://clip-farm-bucket/gaming/",
        "r2://clip-farm-bucket/gaming/",
    ],
)
def test_rsync_argv_rejects_blank_or_object_store_remote(tmp_path: Path, bad_remote: str) -> None:
    sync = _load_sync_api()
    mp4, _ = _make_listed_clip(successful_clips_dir(tmp_path), "clip_00")
    batch = sync.plan_batch([mp4])

    with pytest.raises(ValueError):
        sync.rsync_argv(batch, remote=bad_remote)


def test_sync_batch_uses_scrubbed_env_and_deletes_laptop_copies_on_success(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sync = _load_sync_api()
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini")
    monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "secret-ig")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "secret-yt")
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@tailscale-host/db")

    pairs = _make_publish_five(tmp_path)
    carry_mp4, carry_listing = _make_listed_clip(successful_clips_dir(tmp_path), "clip_carry")
    unsuc_dir = unsuccessful_clips_dir(tmp_path) / "clip_bad"
    unsuc_dir.mkdir(parents=True)
    unsuc_mp4 = unsuc_dir / "clip_bad.mp4"
    unsuc_mp4.write_bytes(b"unsuccessful-stay-local")

    batch = sync.plan_batch([mp4 for mp4, _ in pairs])
    remote = "racknerd:/srv/clip-farm/gaming/"
    seen: list[tuple[list[str], dict[str, str]]] = []

    def fake_runner(
        argv: list[str],
        *,
        env: dict[str, str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        seen.append((argv, env))
        for mp4, listing_path in pairs:
            assert mp4.is_file()
            assert listing_path.is_file()
        return subprocess.CompletedProcess(argv, 0, "", "")

    sync.sync_batch(batch, remote=remote, runner=fake_runner)

    assert len(seen) == 1
    ran_argv, ran_env = seen[0]
    assert ran_argv == sync.rsync_argv(batch, remote=remote)
    assert isinstance(ran_env, dict)
    for secret in ("GEMINI_API_KEY", "INSTAGRAM_ACCESS_TOKEN", "YOUTUBE_REFRESH_TOKEN", "DATABASE_URL"):
        assert secret not in ran_env

    for mp4, listing_path in pairs:
        assert not mp4.exists()
        assert not listing_path.exists()

    assert carry_mp4.is_file()
    assert carry_listing.is_file()
    assert unsuc_mp4.is_file()


def test_sync_batch_leaves_laptop_copies_and_listings_intact_on_rsync_failure(tmp_path: Path) -> None:
    sync = _load_sync_api()
    pairs = _make_publish_five(tmp_path)
    originals = [(mp4.read_bytes(), lst.read_text(encoding="utf-8")) for mp4, lst in pairs]
    batch = sync.plan_batch([mp4 for mp4, _ in pairs])

    def failing_runner(
        argv: list[str],
        *,
        env: dict[str, str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        del env
        return subprocess.CompletedProcess(argv, 23, "", "rsync: permission denied")

    with pytest.raises(sync.SyncError):
        sync.sync_batch(batch, remote="racknerd:/srv/clip-farm/gaming/", runner=failing_runner)

    for (mp4, lst), (orig_mp4, orig_lst) in zip(pairs, originals, strict=True):
        assert mp4.is_file()
        assert lst.is_file()
        assert mp4.read_bytes() == orig_mp4
        assert lst.read_text(encoding="utf-8") == orig_lst


def test_sync_batch_retries_connection_closure_every_five_minutes_then_lands(
    tmp_path: Path,
) -> None:
    sync = _load_sync_api()
    pairs = _make_publish_five(tmp_path)
    batch = sync.plan_batch([mp4 for mp4, _ in pairs])
    attempts = {"n": 0}
    slept: list[float] = []

    def flaky_runner(
        argv: list[str],
        *,
        env: dict[str, str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        del env
        attempts["n"] += 1
        if attempts["n"] < 3:
            return subprocess.CompletedProcess(
                argv,
                12,
                "",
                "rsync: connection unexpectedly closed (0 bytes received so far) [sender]",
            )
        return subprocess.CompletedProcess(argv, 0, "", "")

    sync.sync_batch(
        batch,
        remote="racknerd:/srv/clip-farm/gaming/",
        runner=flaky_runner,
        sleeper=slept.append,
    )

    assert attempts["n"] == 3
    assert slept == [sync.CONNECTION_RETRY_SECONDS, sync.CONNECTION_RETRY_SECONDS]
    for mp4, listing_path in pairs:
        assert not mp4.exists()
        assert not listing_path.exists()


def test_sync_batch_connection_closure_stops_after_max_retries_without_deleting(
    tmp_path: Path,
) -> None:
    sync = _load_sync_api()
    pairs = _make_publish_five(tmp_path)
    batch = sync.plan_batch([mp4 for mp4, _ in pairs])
    slept: list[float] = []

    def always_closed(
        argv: list[str],
        *,
        env: dict[str, str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        del env
        return subprocess.CompletedProcess(
            argv,
            12,
            "",
            "rsync error: error in rsync protocol data stream (code 12)",
        )

    with pytest.raises(sync.SyncError, match="rsync exited 12"):
        sync.sync_batch(
            batch,
            remote="racknerd:/srv/clip-farm/gaming/",
            runner=always_closed,
            sleeper=slept.append,
            max_connection_retries=2,
        )

    assert slept == [sync.CONNECTION_RETRY_SECONDS, sync.CONNECTION_RETRY_SECONDS]
    for mp4, listing_path in pairs:
        assert mp4.is_file()
        assert listing_path.is_file()


def test_sync_batch_leaves_files_intact_when_runner_raises_oserror(tmp_path: Path) -> None:
    sync = _load_sync_api()
    pairs = _make_publish_five(tmp_path)
    batch = sync.plan_batch([mp4 for mp4, _ in pairs])

    def missing_rsync(
        argv: list[str],
        *,
        env: dict[str, str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        del argv, env
        raise FileNotFoundError("rsync binary not found")

    with pytest.raises(sync.SyncError):
        sync.sync_batch(batch, remote="racknerd:/srv/clip-farm/gaming/", runner=missing_rsync)

    for mp4, lst in pairs:
        assert mp4.is_file()
        assert lst.is_file()


def test_sync_batch_does_not_recut_mp4_or_rewrite_listing_copy(tmp_path: Path) -> None:
    sync = _load_sync_api()
    pairs = _make_publish_five(tmp_path)
    originals = [(mp4.read_bytes(), lst.read_text(encoding="utf-8")) for mp4, lst in pairs]
    batch = sync.plan_batch([mp4 for mp4, _ in pairs])

    def inspecting_runner(
        argv: list[str],
        *,
        env: dict[str, str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        del env
        for (mp4, lst), (orig_mp4, orig_lst) in zip(pairs, originals, strict=True):
            assert mp4.read_bytes() == orig_mp4
            assert lst.read_text(encoding="utf-8") == orig_lst
        return subprocess.CompletedProcess(argv, 0, "", "")

    sync.sync_batch(batch, remote="racknerd:/srv/clip-farm/gaming/", runner=inspecting_runner)


def test_sync_batch_refuses_if_listing_disappears_before_transfer(tmp_path: Path) -> None:
    sync = _load_sync_api()
    pairs = _make_publish_five(tmp_path)
    batch = sync.plan_batch([mp4 for mp4, _ in pairs])
    pairs[2][1].unlink()

    called = False

    def should_not_run(
        argv: list[str],
        *,
        env: dict[str, str],
        **_kwargs: object,
    ) -> subprocess.CompletedProcess[str]:
        nonlocal called
        del env
        called = True
        return subprocess.CompletedProcess(argv, 0, "", "")

    with pytest.raises(FileNotFoundError):
        sync.sync_batch(batch, remote="racknerd:/srv/clip-farm/gaming/", runner=should_not_run)

    assert not called
    for idx, (mp4, lst) in enumerate(pairs):
        assert mp4.is_file()
        if idx != 2:
            assert lst.is_file()
