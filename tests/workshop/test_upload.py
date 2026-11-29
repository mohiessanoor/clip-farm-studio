"""The worker opens the browser. The till does not."""

import asyncio
from pathlib import Path

import pytest

from domain.clip import Clip
from domain.upload import UploadError
from workshop.upload import post_youtube


def test_the_browser_is_opened_with_async_playwright() -> None:
    source = Path("workshop/browser.py").read_text(encoding="utf-8")
    assert "async with async_playwright() as " in source
    assert '--no-sandbox' in source
    assert "https://www.youtube.com/upload" in source
    assert "headless=False" in source
    assert "youtube session was rejected" in source
    assert "Xvfb" in source
    display = source.index("_ensure_display()")
    driver = source.index("async with async_playwright() as ")
    assert display < driver
    assert "env=dict(os.environ)" in source

#require session is a browser concern not a rail concern
def test_the_rail_asks_a_publisher_for_each_platform() -> None:
    from domain.upload import Platform
    from workshop.upload import publisher_for

    names = {platform: publisher_for(platform).__name__ for platform in Platform}
    assert names == {
        Platform.YOUTUBE: "post_youtube",
        Platform.INSTAGRAM: "post_instagram",
        Platform.TIKTOK: "post_tiktok",
    }
    rail = Path("rail/__init__.py").read_text(encoding="utf-8")
    upload_run = rail[rail.index("def upload_run") :]
    assert "publisher_for(platform)" in upload_run
    assert "require_session" not in upload_run

#consistent rule: missing capability must fail

def test_instagram_reports_a_missing_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from workshop.upload import post_instagram

    monkeypatch.delenv("INSTAGRAM_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("UPLOAD_SESSION_DIR", str(tmp_path))
    (tmp_path / "instagram.json").write_text("{}", encoding="utf-8")
    clip = Clip(start=0, end=60, text="spoken words", path=tmp_path / "clip_000.mp4")
    with pytest.raises(UploadError, match="INSTAGRAM_ACCESS_TOKEN is not set"):
        asyncio.run(post_instagram(clip))


def test_a_youtube_insert_is_public() -> None:
    from workshop.youtube import insert_body

    clip = Clip(start=0, end=60, text="spoken words", path=Path("clip_000.mp4"))
    body = insert_body(clip)
    assert body["status"]["privacyStatus"] == "public"


def test_a_youtube_insert_uploads_the_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import json
    import urllib.request

    from workshop.youtube import publish_video

    clip_path = tmp_path / "clip_000.mp4"
    clip_path.write_bytes(b"public-clip")
    client = tmp_path / "youtube-client.json"
    client.write_text(
        json.dumps({"installed": {"client_id": "client-id", "client_secret": "client-secret"}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "refresh-test")
    monkeypatch.setenv("YOUTUBE_CLIENT_FILE", str(client))
    seen: list[urllib.request.Request] = []

    class _Answer:
        def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
            self.status = status
            self.headers = headers
            self._body = body

        def read(self) -> bytes:
            return self._body

        def __enter__(self) -> "_Answer":
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

    def fake_urlopen(request: urllib.request.Request, timeout: object = None) -> _Answer:
        seen.append(request)
        if request.full_url.startswith("https://oauth2.googleapis.com/token"):
            return _Answer(200, {}, b'{"access_token":"access-test"}')
        if "uploadType=resumable" in request.full_url:
            return _Answer(200, {"Location": "https://upload.example/session"}, b"")
        if request.full_url == "https://upload.example/session":
            return _Answer(200, {}, b'{"id":"abc123"}')
        raise AssertionError(request.full_url)

    monkeypatch.setattr("workshop.youtube.urllib.request.urlopen", fake_urlopen)
    clip = Clip(start=0, end=60, text="spoken words", path=clip_path)
    assert publish_video(clip) == "https://youtu.be/abc123"
    refresh, opening, upload = seen
    assert refresh.method == "POST"
    assert b"refresh_token=refresh-test" in (refresh.data or b"")
    sent = json.loads(opening.data or b"")
    assert sent["status"]["privacyStatus"] == "public"
    assert opening.get_header("X-upload-content-length") == str(clip_path.stat().st_size)
    assert upload.method == "PUT"
    assert upload.data == b"public-clip"
    assert upload.get_header("Authorization") == "Bearer access-test"


def test_youtube_reports_a_missing_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    async def browser_opened(_clip: Clip, _platform: object) -> str | None:
        raise UploadError("browser opened")

    monkeypatch.delenv("YOUTUBE_REFRESH_TOKEN", raising=False)
    client = tmp_path / "youtube-client.json"
    client.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("YOUTUBE_CLIENT_FILE", str(client))
    monkeypatch.setenv("UPLOAD_SESSION_DIR", str(tmp_path))
    (tmp_path / "youtube.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr("workshop.browser.post_with_browser", browser_opened)
    clip = Clip(start=0, end=60, text="spoken words", path=tmp_path / "clip_000.mp4")
    with pytest.raises(UploadError, match="YOUTUBE_REFRESH_TOKEN is not set"):
        asyncio.run(post_youtube(clip))


def test_a_missing_session_directory_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from workshop.upload import post_tiktok

    monkeypatch.delenv("UPLOAD_SESSION_DIR", raising=False)
    clip = Clip(start=0, end=60, text="spoken words", path=tmp_path / "clip_000.mp4")
    with pytest.raises(UploadError, match="UPLOAD_SESSION_DIR is not set"):
        asyncio.run(post_tiktok(clip))
