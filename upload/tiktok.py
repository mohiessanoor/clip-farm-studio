"""Post one clip by opening the TikTok upload page."""

from config.credentials import TikTokCredentials
from domain.clip import Clip
from domain.upload import Platform

from upload.browser import post_with_browser


async def post_tiktok(clip: Clip, creds: TikTokCredentials) -> str | None:
    return await post_with_browser(clip, Platform.TIKTOK, creds.session_dir)
