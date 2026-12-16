"""Stage 6.5 milestone 3: composition root `python -m cadence once`."""

from __future__ import annotations

from pathlib import Path

import pytest

from cadence.pick import Pick
from cadence.request import CadenceRequestError, RequestResult
from domain.upload import Platform


def _load_main_module():
    from cadence import __main__ as cadence_main

    return cadence_main


def _valid_argv(
    tmp_path: Path,
    *,
    platform: str = "youtube",
    base_url: str = "http://127.0.0.1:8000",
    posted_today: str = "2",
    daily_cap: str = "5",
) -> list[str]:
    return [
        "once",
        "--platform",
        platform,
        "--base-url",
        base_url,
        "--media-root",
        str(tmp_path),
        "--posted-today",
        posted_today,
        "--daily-cap",
        daily_cap,
    ]


def _refuse_calls(monkeypatch: pytest.MonkeyPatch, cadence_main: object) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("must not call pick_next or post_upload on bad argv")

    monkeypatch.setattr(cadence_main, "pick_next", refuse)
    monkeypatch.setattr(cadence_main, "post_upload", refuse)


@pytest.mark.parametrize(
    "bad_argv",
    [
        [],
        [
            "--platform",
            "youtube",
            "--base-url",
            "http://127.0.0.1:8000",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "0",
            "--daily-cap",
            "5",
        ],
        [
            "loop",
            "--platform",
            "youtube",
            "--base-url",
            "http://127.0.0.1:8000",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "0",
            "--daily-cap",
            "5",
        ],
        [
            "once",
            "--base-url",
            "http://127.0.0.1:8000",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "0",
            "--daily-cap",
            "5",
        ],
        [
            "once",
            "--platform",
            "snapchat",
            "--base-url",
            "http://127.0.0.1:8000",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "0",
            "--daily-cap",
            "5",
        ],
        [
            "once",
            "--platform",
            "youtube",
            "--base-url",
            "http://127.0.0.1:8000",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "0",
            "--daily-cap",
            "5",
            "extra-junk",
        ],
    ],
)
def test_bad_command_or_platform_prints_usage_and_exits_2(
    bad_argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cadence_main = _load_main_module()
    _refuse_calls(monkeypatch, cadence_main)

    assert cadence_main.main(bad_argv) == 2
    assert "usage:" in capsys.readouterr().err.lower()


@pytest.mark.parametrize(
    "bad_argv",
    [
        [
            "once",
            "--platform",
            "youtube",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "0",
            "--daily-cap",
            "5",
        ],
        [
            "once",
            "--platform",
            "youtube",
            "--base-url",
            "http://127.0.0.1:8000",
            "--posted-today",
            "0",
            "--daily-cap",
            "5",
        ],
        [
            "once",
            "--platform",
            "youtube",
            "--base-url",
            "http://127.0.0.1:8000",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "0",
        ],
        [
            "once",
            "--platform",
            "youtube",
            "--base-url",
            "http://127.0.0.1:8000",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "two",
            "--daily-cap",
            "5",
        ],
        [
            "once",
            "--platform",
            "youtube",
            "--base-url",
            "http://127.0.0.1:8000",
            "--media-root",
            "/srv/media",
            "--posted-today",
            "0",
            "--daily-cap",
            "five",
        ],
    ],
)
def test_missing_or_non_integer_required_flags_print_usage_and_exit_2(
    bad_argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cadence_main = _load_main_module()
    _refuse_calls(monkeypatch, cadence_main)

    assert cadence_main.main(bad_argv) == 2
    assert "usage:" in capsys.readouterr().err.lower()


@pytest.mark.parametrize(
    ("posted_today", "daily_cap"),
    [("-1", "5"), ("-1", "0"), ("0", "-1"), ("0", "0")],
)
def test_negative_posted_today_or_non_positive_daily_cap_prints_usage_and_exits_2(
    tmp_path: Path,
    posted_today: str,
    daily_cap: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cadence_main = _load_main_module()
    _refuse_calls(monkeypatch, cadence_main)

    argv = _valid_argv(tmp_path, posted_today=posted_today, daily_cap=daily_cap)

    assert cadence_main.main(argv) == 2
    assert "usage:" in capsys.readouterr().err.lower()


@pytest.mark.parametrize("platform_name", ["youtube", "instagram", "tiktok"])
def test_happy_path_picks_and_posts_selected_clip_and_exits_0(
    tmp_path: Path,
    platform_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cadence_main = _load_main_module()
    platform = Platform(platform_name)
    chosen = Pick(
        job_id="job-11",
        clip_id="0",
        platform=platform,
        path=tmp_path / "clip_00" / "clip_00.mp4",
    )
    seen: dict[str, object] = {}

    def fake_pick_next(
        candidates: object,
        uploads: object,
        *,
        platform: Platform,
        media_root: Path,
        posted_today: int,
        daily_cap: int,
    ) -> Pick:
        del candidates, uploads
        seen["pick_platform"] = platform
        seen["media_root"] = media_root
        seen["posted_today"] = posted_today
        seen["daily_cap"] = daily_cap
        return chosen

    def fake_post_upload(pick: Pick, *, base_url: str, client: object = None) -> RequestResult:
        del client
        seen["posted_pick"] = pick
        seen["base_url"] = base_url
        return RequestResult(
            ok=True,
            status_code=200,
            job_id=pick.job_id,
            clip_id=pick.clip_id,
            platform=pick.platform,
            upload_status="uploading",
        )

    monkeypatch.setattr(cadence_main, "pick_next", fake_pick_next)
    monkeypatch.setattr(cadence_main, "post_upload", fake_post_upload)

    rc = cadence_main.main(
        _valid_argv(
            tmp_path,
            platform=platform_name,
            base_url="http://127.0.0.1:8000",
            posted_today="2",
            daily_cap="5",
        )
    )

    assert rc == 0
    assert seen["pick_platform"] is platform
    assert seen["media_root"] == tmp_path
    assert seen["posted_today"] == 2
    assert seen["daily_cap"] == 5
    assert seen["posted_pick"] == chosen
    assert seen["base_url"] == "http://127.0.0.1:8000"


def test_idle_tick_when_pick_next_returns_none_skips_post_and_exits_0(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cadence_main = _load_main_module()

    def fake_pick_next(*_args: object, **_kwargs: object) -> None:
        return None

    def refuse_post(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("must not POST when pick_next returns None")

    monkeypatch.setattr(cadence_main, "pick_next", fake_pick_next)
    monkeypatch.setattr(cadence_main, "post_upload", refuse_post)

    assert cadence_main.main(_valid_argv(tmp_path)) == 0


def test_cadence_request_error_prints_error_to_stderr_and_exits_1(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cadence_main = _load_main_module()
    chosen = Pick(
        job_id="job-11",
        clip_id="0",
        platform=Platform.YOUTUBE,
        path=tmp_path / "clip_00" / "clip_00.mp4",
    )

    monkeypatch.setattr(cadence_main, "pick_next", lambda *_a, **_k: chosen)

    def boom(*_args: object, **_kwargs: object) -> None:
        raise CadenceRequestError("HTTP 503: rail unreachable", status_code=503)

    monkeypatch.setattr(cadence_main, "post_upload", boom)

    assert cadence_main.main(_valid_argv(tmp_path)) == 1
    assert "rail unreachable" in capsys.readouterr().err


def test_omitted_posted_today_uses_till_count_and_exits_0(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cadence_main = _load_main_module()
    seen: dict[str, object] = {}

    def fake_pick_next(*_args: object, **kwargs: object):
        seen["posted_today"] = kwargs["posted_today"]
        return None

    monkeypatch.setattr(cadence_main, "pick_next", fake_pick_next)
    monkeypatch.setattr(cadence_main, "post_upload", lambda *_a, **_k: None)
    argv = [
        "once",
        "--platform",
        "youtube",
        "--base-url",
        "http://127.0.0.1:8000",
        "--media-root",
        str(tmp_path),
        "--daily-cap",
        "5",
    ]
    assert cadence_main.main(argv) == 0
    assert seen["posted_today"] == 0
