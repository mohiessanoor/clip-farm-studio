"""The worker opens the browser. The till does not."""

from pathlib import Path

import pytest

from config.credentials import (
    InstagramCredentials,
    TikTokCredentials,
    YouTubeCredentials,
)
from config.loader import CredentialError, load_tiktok_credentials
from domain.clip import Clip


def test_the_browser_opens_with_scrubbed_display_and_rejects_bad_youtube_session(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import asyncio
    import sys
    import types

    from domain.upload import Platform, UploadError
    from upload.browser import post_with_browser

    (tmp_path / "youtube.json").write_text("{}", encoding="utf-8")
    clip = Clip(start=0, end=60, text="spoken words", path=tmp_path / "clip_000.mp4")
    events: list[str] = []
    launch_kwargs: dict[str, object] = {}
    navigated: list[str] = []

    class _FakePage:
        url = "https://accounts.google.com/v3/signin"

        def set_default_timeout(self, _ms: int) -> None:
            return None

        async def goto(self, url: str, **_kwargs: object) -> None:
            navigated.append(url)

    class _FakeContext:
        async def new_page(self) -> _FakePage:
            return _FakePage()

    class _FakeBrowser:
        async def new_context(self, **_kwargs: object) -> _FakeContext:
            return _FakeContext()

        async def close(self) -> None:
            return None

    class _FakeChromium:
        async def launch(self, **kwargs: object) -> _FakeBrowser:
            events.append("launch")
            launch_kwargs.update(kwargs)
            return _FakeBrowser()

    class _FakePlaywrightCM:
        async def __aenter__(self) -> object:
            return types.SimpleNamespace(chromium=_FakeChromium())

        async def __aexit__(self, *_args: object) -> None:
            return None

    fake_async_api = types.ModuleType("playwright.async_api")
    fake_async_api.async_playwright = lambda: _FakePlaywrightCM()
    fake_async_api.TimeoutError = TimeoutError
    fake_pkg = types.ModuleType("playwright")
    fake_pkg.async_api = fake_async_api

    monkeypatch.setitem(sys.modules, "playwright", fake_pkg)
    monkeypatch.setitem(sys.modules, "playwright.async_api", fake_async_api)
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-leak-to-chrome")
    monkeypatch.setattr(
        "upload.browser._ensure_display",
        lambda: events.append("display") or ":99",
    )

    with pytest.raises(UploadError, match=r"youtube session was rejected \(accounts\.google\.com\)"):
        asyncio.run(post_with_browser(clip, Platform.YOUTUBE, tmp_path))

    assert events == ["display", "launch"]
    assert navigated == ["https://www.youtube.com/upload"]
    assert launch_kwargs["headless"] is False
    assert "--no-sandbox" in launch_kwargs["args"]
    env = launch_kwargs["env"]
    assert isinstance(env, dict)
    assert env["DISPLAY"] == ":99"
    assert "GEMINI_API_KEY" not in env


def test_tiktok_studio_posts_and_confirms_post_now(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Studio direct post: file → Post → Post now → content page."""
    import asyncio
    import sys
    import types

    from domain.upload import Platform
    from upload.browser import post_with_browser

    (tmp_path / "tiktok.json").write_text("{}", encoding="utf-8")
    clip = Clip(start=0, end=60, text="spoken words", path=tmp_path / "clip_000.mp4")
    clicks: list[str] = []
    files: list[str] = []

    class _FakeLocator:
        def __init__(self, name: str = "") -> None:
            self.name = name

        @property
        def first(self) -> "_FakeLocator":
            return self

        async def wait_for(self, **_kwargs: object) -> None:
            return None

        async def count(self) -> int:
            return 1

        async def is_enabled(self) -> bool:
            return True

        async def is_visible(self) -> bool:
            return True

        async def click(self) -> None:
            clicks.append(self.name or "click")

        async def fill(self, text: str) -> None:
            clicks.append(f"fill:{text[:20]}")

        async def set_input_files(self, path: str) -> None:
            files.append(path)

        async def inner_text(self) -> str:
            if self.name == "body":
                return "Uploaded (1MB)"
            return self.name

    class _FakePage:
        url = "https://www.tiktok.com/tiktokstudio/upload?from=upload"

        def set_default_timeout(self, _ms: int) -> None:
            return None

        async def goto(self, url: str, **_kwargs: object) -> None:
            self.url = url

        def locator(self, selector: str) -> _FakeLocator:
            if selector == "body":
                return _FakeLocator("body")
            if "file" in selector:
                return _FakeLocator("file")
            if "textbox" in selector or "contenteditable" in selector:
                return _FakeLocator("caption")
            return _FakeLocator(selector)

        def get_by_role(self, role: str, name: str | None = None, **_kwargs: object) -> _FakeLocator:
            label = name or role
            loc = _FakeLocator(str(label))

            async def _wait(**_k: object) -> None:
                if label == "Post now":
                    # First wait succeeds so the modal is confirmed.
                    return None

            loc.wait_for = _wait  # type: ignore[method-assign]
            return loc

        async def wait_for_timeout(self, _ms: int) -> None:
            # After Post now, move to content so the publisher exits.
            if "Post now" in clicks:
                self.url = "https://www.tiktok.com/tiktokstudio/content"
            return None

        async def evaluate(self, _script: str) -> None:
            return None

    class _FakeContext:
        async def new_page(self) -> _FakePage:
            return _FakePage()

    class _FakeBrowser:
        async def new_context(self, **_kwargs: object) -> _FakeContext:
            return _FakeContext()

        async def close(self) -> None:
            return None

    class _FakeChromium:
        async def launch(self, **_kwargs: object) -> _FakeBrowser:
            return _FakeBrowser()

    class _FakePlaywrightCM:
        async def __aenter__(self) -> object:
            return types.SimpleNamespace(chromium=_FakeChromium())

        async def __aexit__(self, *_args: object) -> None:
            return None

    fake_async_api = types.ModuleType("playwright.async_api")
    fake_async_api.async_playwright = lambda: _FakePlaywrightCM()
    fake_async_api.TimeoutError = TimeoutError
    fake_pkg = types.ModuleType("playwright")
    fake_pkg.async_api = fake_async_api
    monkeypatch.setitem(sys.modules, "playwright", fake_pkg)
    monkeypatch.setitem(sys.modules, "playwright.async_api", fake_async_api)
    monkeypatch.setattr("upload.browser._ensure_display", lambda: None)

    result = asyncio.run(post_with_browser(clip, Platform.TIKTOK, tmp_path))
    assert "tiktokstudio/content" in (result or "")
    assert files and files[0].endswith("clip_000.mp4")
    assert "Post" in clicks
    assert "Post now" in clicks


#require session is a browser concern not a rail concern
def test_the_rail_asks_a_publisher_for_each_platform(tmp_path: Path) -> None:
    from domain.upload import Platform
    from upload import publisher_for

    creds_by_platform = {
        Platform.YOUTUBE: YouTubeCredentials(refresh_token="rt", client_file=tmp_path / "c.json"),
        Platform.INSTAGRAM: InstagramCredentials(access_token="at", user_id="uid"),
        Platform.TIKTOK: TikTokCredentials(session_dir=tmp_path),
    }
    names = {
        platform: publisher_for(platform, creds_by_platform[platform]).__name__
        for platform in Platform
    }
    assert names == {
        Platform.YOUTUBE: "post_youtube",
        Platform.INSTAGRAM: "post_instagram",
        Platform.TIKTOK: "post_tiktok",
    }
    rail = Path("rail/worker.py").read_text(encoding="utf-8")
    upload_run = rail[rail.index("def upload_run") :]
    assert "publisher_for(platform, creds)" in upload_run
    assert "require_session" not in upload_run


#consistent rule: missing capability must fail
def test_instagram_reports_a_missing_token() -> None:
    with pytest.raises(ValueError, match="InstagramCredentials requires access_token"):
        InstagramCredentials(access_token="", user_id="123")


def test_a_youtube_insert_is_public() -> None:
    from listing import Listing
    from upload.youtube import insert_body

    clip = Clip(start=0, end=60, text="spoken words", path=Path("clip_000.mp4"))
    listing = Listing(title="spoken words", description="spoken words", hashtags=())
    body = insert_body(clip, listing)
    assert body["status"]["privacyStatus"] == "public"


def test_a_youtube_insert_uploads_the_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import json
    import urllib.request

    from listing import Listing, write_listing
    from upload.youtube import publish_video

    clip_path = tmp_path / "clip_000.mp4"
    clip_path.write_bytes(b"public-clip")
    write_listing(
        clip_path,
        Listing(title="spoken words", description="spoken words", hashtags=()),
    )
    client = tmp_path / "youtube-client.json"
    client.write_text(
        json.dumps({"installed": {"client_id": "client-id", "client_secret": "client-secret"}}),
        encoding="utf-8",
    )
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

    monkeypatch.setattr("upload.youtube.urllib.request.urlopen", fake_urlopen)
    clip = Clip(start=0, end=60, text="spoken words", path=clip_path)
    creds = YouTubeCredentials(refresh_token="refresh-test", client_file=client)
    assert publish_video(clip, creds) == "https://youtu.be/abc123"
    refresh, opening, upload = seen
    assert refresh.method == "POST"
    assert b"refresh_token=refresh-test" in (refresh.data or b"")
    sent = json.loads(opening.data or b"")
    assert sent["status"]["privacyStatus"] == "public"
    assert opening.get_header("X-upload-content-length") == str(clip_path.stat().st_size)
    assert upload.method == "PUT"
    assert upload.data == b"public-clip"
    assert upload.get_header("Authorization") == "Bearer access-test"


def test_youtube_reports_a_missing_token(tmp_path: Path) -> None:
    client = tmp_path / "youtube-client.json"
    client.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="YouTubeCredentials requires refresh_token"):
        YouTubeCredentials(refresh_token="", client_file=client)


def test_a_missing_session_directory_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("UPLOAD_SESSION_DIR", raising=False)
    with pytest.raises(CredentialError, match="UPLOAD_SESSION_DIR is not set"):
        load_tiktok_credentials()


@pytest.mark.parametrize("bad_clip_id", ["99", "-1", "not-an-int"])
def test_upload_run_marks_upload_failed_on_invalid_clip_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad_clip_id: str
) -> None:
    from config.credentials import RailCredentials, WorkerCredentials
    from domain.job import CurrentStep, job_at_step, job_complete, job_new
    from domain.source import path_source
    from domain.upload import Platform, Upload, UploadStatus, request_upload
    from rail import upload_run

    media = tmp_path / "source.mp4"
    media.write_bytes(b"clip")
    clip = Clip(start=0, end=60, text="spoken", path=tmp_path / "clip_000.mp4")
    job = job_complete(
        job_at_step(job_new("job-up-1", path_source(media, tmp_path)), CurrentStep.PROBE),
        (clip,),
    )
    upload = request_upload(None, "job-up-1", bad_clip_id, Platform.YOUTUBE)
    saved: list[Upload] = []

    class _Conn:
        def __enter__(self) -> "_Conn":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(
        "rail.worker._worker_creds",
        WorkerCredentials(rail=RailCredentials(database_url="postgresql://test")),
    )
    monkeypatch.setattr("rail.worker.psycopg.connect", lambda *_args, **_kwargs: _Conn())
    monkeypatch.setattr("rail.worker.fetch_job", lambda _conn, _job_id: job)
    monkeypatch.setattr("rail.worker.fetch_upload", lambda _conn, _j, _c, _p: upload)
    monkeypatch.setattr("rail.worker.save_upload", lambda _conn, row: saved.append(row))

    with pytest.raises(Exception):
        upload_run("job-up-1", bad_clip_id, Platform.YOUTUBE.value)

    assert len(saved) == 1
    assert saved[0].status is UploadStatus.FAILED
    assert saved[0].error

