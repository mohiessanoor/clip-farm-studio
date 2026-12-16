"""Post one clip through TikTok Studio in Playwright (direct post)."""

from config.credentials import TikTokCredentials
from domain.clip import Clip
from domain.upload import Platform
from listing import read_listing
from upload.browser import post_with_browser
from upload.fields import pack_caption

_CAPTION_LIMIT = 150


async def post_tiktok(clip: Clip, creds: TikTokCredentials) -> str | None:
    """Studio upload → Post → Post now if the content-check modal appears."""
    caption = pack_caption(read_listing(clip.path), _CAPTION_LIMIT)
    return await post_with_browser(clip, Platform.TIKTOK, creds.session_dir, caption=caption)
