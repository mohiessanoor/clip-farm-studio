"""The browser fallback. One job-scoped Chrome, then it closes."""

import asyncio
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from config.loader import safe_subprocess_env
from domain.clip import Clip
from domain.upload import Platform, UploadError, require_session

_UPLOAD_PAGE = {
    Platform.YOUTUBE: "https://www.youtube.com/upload",
    Platform.INSTAGRAM: "https://www.instagram.com/",
    Platform.TIKTOK: "https://www.tiktok.com/upload",
}

# YouTube's title box rejects anything longer. The passage belongs in the description.
_YOUTUBE_TITLE_LIMIT = 100
_YOUTUBE_CAPTION_LIMIT = 5000
_YOUTUBE_STEP_MS = 180_000
_YOUTUBE_SLOT_MS = 45_000
##treat xvfb as infrastructure, not just a temporary fixture. module owns the virutal display lifecycle.
_display: subprocess.Popen[bytes] | None = None


async def post_with_browser(
    clip: Clip,
    platform: Platform,
    session_root: Path,
) -> str | None:
    """Open one browser, attach the file, and leave. The block closes the browser."""
    if not str(session_root).strip():
        raise UploadError("UPLOAD_SESSION_DIR is not set")
    session = require_session(platform, session_root)
    from playwright.async_api import async_playwright

    # The driver is the process that starts Chrome, and it copies the environment at birth.
    # Xvfb has to be up before that, and the launch has to hand Chrome DISPLAY without secrets.
    # The cook image runs as root. Chromium refuses the sandbox there.
    display = _ensure_display()
    browser_env: dict[str, str | float | bool] = {**safe_subprocess_env(), "DISPLAY": display}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=False,
            args=["--no-sandbox"],
            env=browser_env,
        )
        loop = asyncio.get_running_loop()

        def _close() -> None:
            asyncio.create_task(browser.close())

        #process lifecycle. abnormal termination ie ctrl c, sigterm
        for signum in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(signum, _close)
            except (NotImplementedError, RuntimeError):
                break
        context = await browser.new_context(storage_state=str(session))
        page = await context.new_page()
        await page.goto(_UPLOAD_PAGE[platform], wait_until="domcontentloaded")
        if platform is Platform.YOUTUBE:
            return await _post_youtube(page, clip)
        await page.locator("input[type=file]").set_input_files(str(clip.path))
        await page.get_by_role("textbox").first.fill(clip.text)
        await page.get_by_role("button", name="Upload").click()
        return str(page.url) or None


def _ensure_display() -> str:
    #updates global variable.
    global _display
    existing = os.environ.get("DISPLAY")
    if existing:
        return existing
    _display = subprocess.Popen(
        ["Xvfb", ":99", "-screen", "0", "1280x800x24", "-nolisten", "tcp"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=safe_subprocess_env(),
    )
    os.environ["DISPLAY"] = ":99"
    time.sleep(0.3)
    if _display.poll() is not None:
        raise UploadError("virtual display failed to start")
    return ":99"


def _youtube_account_page(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    if host == "accounts.google.com" or host.endswith(".accounts.google.com"):
        return True
    return host.endswith("google.com") and any(
        part in path for part in ("signin", "sorry", "challenge")
    )


def _reject_youtube(url: str) -> None:
    host = urlparse(url).hostname or "unknown"
    raise UploadError(f"youtube session was rejected ({host})")


def _youtube_title(text: str) -> str:
    line = " ".join(text.split())
    if not line:
        return "clip"
    return line[:_YOUTUBE_TITLE_LIMIT]


def _youtube_caption(text: str) -> str:
    return text[:_YOUTUBE_CAPTION_LIMIT]


#for slow uploads, wait for the button to be enabled
async def _click_when_enabled(page: Any, selector: str) -> None:
    button = page.locator(selector)
    await button.wait_for(state="attached", timeout=_YOUTUBE_STEP_MS)
    await page.wait_for_function(
        """selector => {
            const el = document.querySelector(selector);
            if (!el) return false;
            return el.getAttribute("aria-disabled") !== "true" && !el.hasAttribute("disabled");
        }""",
        arg=selector,
        timeout=_YOUTUBE_STEP_MS,
    )
    await button.click()


async def _post_youtube(page: Any, clip: Clip) -> str | None:
    """The file slot lives in the upload dialog. A refused login never draws it."""
    from playwright.async_api import TimeoutError as PlaywrightTimeout

    page.set_default_timeout(_YOUTUBE_STEP_MS)
    if _youtube_account_page(page.url):
        _reject_youtube(page.url)
    file_input = page.locator("input[type=file]")
    try:
        await file_input.wait_for(state="attached", timeout=_YOUTUBE_SLOT_MS)
    except PlaywrightTimeout:
        _reject_youtube(page.url)
    await file_input.set_input_files(str(clip.path))
    title = page.locator("#title-textarea #textbox")
    await title.wait_for()
    await title.fill(_youtube_title(clip.text))
    await page.locator("#description-textarea #textbox").fill(_youtube_caption(clip.text))
    await page.locator(
        'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]'
    ).click()
    # Details, then video elements, then checks. Visibility is the last step.
    for _ in range(3):
        await _click_when_enabled(page, "#next-button")
    await page.locator('tp-yt-paper-radio-button[name="UNLISTED"]').click()
    await _click_when_enabled(page, "#done-button")
    link = page.locator('a[href*="youtu.be"]')
    await link.first.wait_for()
    href = await link.first.get_attribute("href")
    if isinstance(href, str) and href:
        return href
    return str(page.url) or None
