"""Post one clip by opening the TikTok upload page."""

from domain.clip import Clip
from domain.upload import Platform

from workshop.browser import post_with_browser


async def post_tiktok(clip: Clip) -> str | None:
    return await post_with_browser(clip, Platform.TIKTOK)
