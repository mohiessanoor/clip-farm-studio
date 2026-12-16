"""Stage 6 upload door: sibling listing.json is required and publishers pack its fields."""

from __future__ import annotations

import asyncio
import json
import sys
import types
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest

from config.credentials import (
    InstagramCredentials,
    RailCredentials,
    TikTokCredentials,
    WorkerCredentials,
    YouTubeCredentials,
)
from domain.clip import Clip
from domain.job import CurrentStep, job_at_step, job_complete, job_new
from domain.source import path_source
from domain.upload import Platform, Upload, UploadError, UploadStatus, request_upload
from listing import Listing, write_listing
from rail import upload_run
from upload import publisher_for


class _HttpAnswer:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status = status
        self.headers = headers
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "_HttpAnswer":
        return self

    def __exit__(self, *_args: object) -> bool:
        return False


def _youtube_client(tmp_path: Path) -> Path:
    client = tmp_path / "youtube-client.json"
    client.write_text(
        json.dumps({"installed": {"client_id": "client-id", "client_secret": "client-secret"}}),
        encoding="utf-8",
    )
    return client


def _stub_youtube_urlopen(
    monkeypatch: pytest.MonkeyPatch,
) -> list[urllib.request.Request]:
    seen: list[urllib.request.Request] = []

    def fake_urlopen(request: urllib.request.Request, timeout: object = None) -> _HttpAnswer:
        del timeout
        seen.append(request)
        if request.full_url.startswith("https://oauth2.googleapis.com/token"):
            return _HttpAnswer(200, {}, b'{"access_token":"access-test"}')
        if "uploadType=resumable" in request.full_url:
            return _HttpAnswer(200, {"Location": "https://upload.example/session"}, b"")
        if request.full_url == "https://upload.example/session":
            return _HttpAnswer(200, {}, b'{"id":"yt-123"}')
        raise AssertionError(request.full_url)

    monkeypatch.setattr("upload.youtube.urllib.request.urlopen", fake_urlopen)
    return seen


def _stub_instagram_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[Path], list[urllib.request.Request]]:
    offered: list[Path] = []
    seen: list[urllib.request.Request] = []

    @contextmanager
    def fake_offered(path: Path) -> Iterator[str]:
        offered.append(path)
        yield f"https://example.trycloudflare.com/{path.name}"

    def fake_urlopen(request: urllib.request.Request, timeout: object = None) -> _HttpAnswer:
        del timeout
        seen.append(request)
        url = request.full_url
        if url.endswith("/media"):
            return _HttpAnswer(200, {}, b'{"id":"container-1"}')
        if "fields=status_code,status" in url:
            return _HttpAnswer(200, {}, b'{"status_code":"FINISHED"}')
        if url.endswith("/media_publish"):
            return _HttpAnswer(200, {}, b'{"id":"media-1"}')
        if "fields=permalink" in url:
            return _HttpAnswer(200, {}, b'{"permalink":"https://instagram.com/reel/abc"}')
        raise AssertionError(url)

    monkeypatch.setattr("upload.instagram._offered_clip", fake_offered)
    monkeypatch.setattr("upload.instagram.urllib.request.urlopen", fake_urlopen)
    return offered, seen


def _stub_tiktok_playwright(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[str], list[str]]:
    launches: list[str] = []
    captions: list[str] = []
    clicks: list[str] = []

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
            captions.append(text)

        async def set_input_files(self, _path: str) -> None:
            return None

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
            return _FakeLocator(str(label))

        async def wait_for_timeout(self, _ms: int) -> None:
            if "Post now" in clicks:
                self.url = "https://www.tiktok.com/tiktokstudio/content"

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
            launches.append("chromium")
            return _FakeBrowser()

    class _FakePlaywrightCM:
        async def __aenter__(self) -> object:
            return types.SimpleNamespace(chromium=_FakeChromium())

        async def __aexit__(self, *_args: object) -> None:
            return None

    fake_async_api = types.ModuleType("playwright.async_api")
    fake_async_api.async_playwright = lambda: _FakePlaywrightCM()  # type: ignore[attr-defined]
    fake_async_api.TimeoutError = TimeoutError  # type: ignore[attr-defined]
    fake_pkg = types.ModuleType("playwright")
    fake_pkg.async_api = fake_async_api  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", fake_pkg)
    monkeypatch.setitem(sys.modules, "playwright.async_api", fake_async_api)
    monkeypatch.setattr("upload.browser._ensure_display", lambda: None)
    return launches, captions


def test_youtube_publisher_refuses_upload_without_sibling_listing_naming_clip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clip_dir = tmp_path / "clip_yt_missing"
    clip_dir.mkdir()
    clip_path = clip_dir / "clip_yt_missing.mp4"
    clip_path.write_bytes(b"mp4-bytes")
    clip = Clip(start=0, end=60, text="spoken words", path=clip_path)
    creds = YouTubeCredentials(refresh_token="refresh-test", client_file=_youtube_client(tmp_path))
    seen = _stub_youtube_urlopen(monkeypatch)

    with pytest.raises((UploadError, FileNotFoundError)) as exc_info:
        asyncio.run(publisher_for(Platform.YOUTUBE, creds)(clip))

    assert "clip_yt_missing" in str(exc_info.value)
    assert "listing" in str(exc_info.value).lower()
    assert seen == []


def test_instagram_publisher_refuses_upload_without_sibling_listing_naming_clip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clip_dir = tmp_path / "clip_ig_missing"
    clip_dir.mkdir()
    clip_path = clip_dir / "clip_ig_missing.mp4"
    clip_path.write_bytes(b"mp4-bytes")
    clip = Clip(start=0, end=60, text="spoken words", path=clip_path)
    creds = InstagramCredentials(access_token="ig-token", user_id="ig-user-1")
    offered, seen = _stub_instagram_transport(monkeypatch)

    with pytest.raises((UploadError, FileNotFoundError)) as exc_info:
        asyncio.run(publisher_for(Platform.INSTAGRAM, creds)(clip))

    assert "clip_ig_missing" in str(exc_info.value)
    assert "listing" in str(exc_info.value).lower()
    assert offered == []
    assert seen == []


def test_tiktok_publisher_refuses_upload_without_sibling_listing_naming_clip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    (session_dir / "tiktok.json").write_text("{}", encoding="utf-8")
    clip_dir = tmp_path / "clip_tt_missing"
    clip_dir.mkdir()
    clip_path = clip_dir / "clip_tt_missing.mp4"
    clip_path.write_bytes(b"mp4-bytes")
    clip = Clip(start=0, end=60, text="spoken words", path=clip_path)
    creds = TikTokCredentials(session_dir=session_dir)
    launches, captions = _stub_tiktok_playwright(monkeypatch)

    with pytest.raises((UploadError, FileNotFoundError)) as exc_info:
        asyncio.run(publisher_for(Platform.TIKTOK, creds)(clip))

    assert "clip_tt_missing" in str(exc_info.value)
    assert "listing" in str(exc_info.value).lower()
    assert launches == []
    assert captions == []


def test_upload_run_marks_upload_failed_naming_clip_when_listing_is_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    media = tmp_path / "source.mp4"
    media.write_bytes(b"source-bytes")
    clip_dir = tmp_path / "clip_worker_unlisted"
    clip_dir.mkdir()
    clip_path = clip_dir / "clip_worker_unlisted.mp4"
    clip_path.write_bytes(b"mp4-bytes")
    clip = Clip(start=0, end=60, text="spoken words", path=clip_path)
    job = job_complete(
        job_at_step(job_new("job-up-list-1", path_source(media, tmp_path)), CurrentStep.PROBE),
        (clip,),
    )
    upload = request_upload(None, "job-up-list-1", "0", Platform.YOUTUBE)
    saved: list[Upload] = []
    seen = _stub_youtube_urlopen(monkeypatch)

    class _Conn:
        def __enter__(self) -> "_Conn":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(
        "rail.worker._worker_creds",
        WorkerCredentials(
            rail=RailCredentials(database_url="postgresql://test"),
            youtube=YouTubeCredentials(
                refresh_token="refresh-test",
                client_file=_youtube_client(tmp_path),
            ),
        ),
    )
    monkeypatch.setattr("rail.worker.psycopg.connect", lambda *_args, **_kwargs: _Conn())
    monkeypatch.setattr("rail.worker.fetch_job", lambda _conn, _job_id: job)
    monkeypatch.setattr("rail.worker.fetch_upload", lambda _conn, _j, _c, _p: upload)
    monkeypatch.setattr("rail.worker.save_upload", lambda _conn, row: saved.append(row))

    with pytest.raises((UploadError, FileNotFoundError)):
        upload_run("job-up-list-1", "0", Platform.YOUTUBE.value)

    assert len(saved) == 1
    assert saved[0].status is UploadStatus.FAILED
    assert saved[0].error is not None
    assert "clip_worker_unlisted" in saved[0].error
    assert "listing" in saved[0].error.lower()
    assert seen == []


def test_youtube_publisher_packs_title_description_and_hashtags_from_listing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clip_dir = tmp_path / "clip_yt_listed"
    clip_dir.mkdir()
    clip_path = clip_dir / "clip_yt_listed.mp4"
    clip_path.write_bytes(b"public-clip")
    listing_path = write_listing(
        clip_path,
        Listing(
            title="Clutch final round comeback",
            description="Spoken passage from listing.\nSubscribe for daily clips.",
            hashtags=("gaming", "clutch", "fps"),
        ),
    )
    clip = Clip(start=0, end=60, text="raw transcript text that must not win", path=clip_path)
    creds = YouTubeCredentials(refresh_token="refresh-test", client_file=_youtube_client(tmp_path))
    seen = _stub_youtube_urlopen(monkeypatch)

    result = asyncio.run(publisher_for(Platform.YOUTUBE, creds)(clip))

    assert result == "https://youtu.be/yt-123"
    _refresh, opening, _upload = seen
    sent = json.loads(opening.data or b"")
    assert sent["snippet"]["title"] == "Clutch final round comeback"
    description = sent["snippet"]["description"]
    assert "Spoken passage from listing." in description
    assert "#gaming" in description
    assert "#clutch" in description
    assert "#fps" in description
    assert listing_path.is_file()


def test_instagram_publisher_packs_caption_from_listing_within_limit_without_deleting_listing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clip_dir = tmp_path / "clip_ig_listed"
    clip_dir.mkdir()
    clip_path = clip_dir / "clip_ig_listed.mp4"
    clip_path.write_bytes(b"reel-clip")
    long_body = "Listing description opening. " + ("word " * 500)
    listing_path = write_listing(
        clip_path,
        Listing(
            title="Ignored Instagram title",
            description=long_body,
            hashtags=("gaming", "clutch"),
        ),
    )
    clip = Clip(start=0, end=60, text="raw transcript text", path=clip_path)
    creds = InstagramCredentials(access_token="ig-token", user_id="ig-user-1")
    _offered, seen = _stub_instagram_transport(monkeypatch)

    result = asyncio.run(publisher_for(Platform.INSTAGRAM, creds)(clip))

    assert result == "https://instagram.com/reel/abc"
    media_req = seen[0]
    form = urllib.parse.parse_qs((media_req.data or b"").decode("utf-8"))
    caption = form["caption"][0]
    assert "Listing description opening." in caption
    assert "#gaming" in caption
    assert "#clutch" in caption
    assert len(caption) <= 2200
    assert listing_path.is_file()


def test_tiktok_publisher_packs_caption_from_listing_within_limit_without_deleting_listing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    (session_dir / "tiktok.json").write_text("{}", encoding="utf-8")
    clip_dir = tmp_path / "clip_tt_listed"
    clip_dir.mkdir()
    clip_path = clip_dir / "clip_tt_listed.mp4"
    clip_path.write_bytes(b"tiktok-clip")
    listing_path = write_listing(
        clip_path,
        Listing(
            title="TikTok hook title",
            description="Listing caption body for Studio.",
            hashtags=("gaming", "clutch"),
        ),
    )
    clip = Clip(start=0, end=60, text="raw transcript text", path=clip_path)
    creds = TikTokCredentials(session_dir=session_dir)
    _launches, captions = _stub_tiktok_playwright(monkeypatch)

    result = asyncio.run(publisher_for(Platform.TIKTOK, creds)(clip))

    assert "tiktokstudio/content" in (result or "")
    assert len(captions) == 1
    caption = captions[0]
    assert "Listing caption body for Studio." in caption
    assert "#gaming" in caption
    assert "#clutch" in caption
    assert len(caption) <= 150
    assert listing_path.is_file()
