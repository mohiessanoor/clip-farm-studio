"""The desk. YouTube calls videos.insert. Instagram calls Graph. TikTok calls its own module."""

from collections.abc import Callable, Coroutine
from typing import Any

from config.credentials import (
    InstagramCredentials,
    TikTokCredentials,
    YouTubeCredentials,
)
from domain.clip import Clip
from domain.upload import Platform, UploadError

from upload.tiktok import post_tiktok

UploadCredentials = YouTubeCredentials | InstagramCredentials | TikTokCredentials


async def post_youtube(clip: Clip, creds: YouTubeCredentials) -> str | None:
    """videos.insert. A missing refresh token never opens the browser."""
    if not creds.refresh_token.strip():
        raise UploadError("YOUTUBE_REFRESH_TOKEN is not set")
    from upload.youtube import publish_video

    return publish_video(clip, creds)


async def post_instagram(clip: Clip, creds: InstagramCredentials) -> str | None:
    from upload.instagram import publish_reel

    return publish_reel(clip, creds)


def publisher_for(
    platform: Platform,
    creds: UploadCredentials,
) -> Callable[[Clip], Coroutine[Any, Any, str | None]]:
    """The platform name picks who posts. The rail does not learn the host."""
    if platform is Platform.YOUTUBE:
        if not isinstance(creds, YouTubeCredentials):
            raise UploadError("youtube publisher requires YouTubeCredentials")

        async def _post_youtube(clip: Clip) -> str | None:
            return await post_youtube(clip, creds)

        _post_youtube.__name__ = "post_youtube"
        return _post_youtube
    if platform is Platform.INSTAGRAM:
        if not isinstance(creds, InstagramCredentials):
            raise UploadError("instagram publisher requires InstagramCredentials")

        async def _post_instagram(clip: Clip) -> str | None:
            return await post_instagram(clip, creds)

        _post_instagram.__name__ = "post_instagram"
        return _post_instagram
    if platform is Platform.TIKTOK:
        if not isinstance(creds, TikTokCredentials):
            raise UploadError("tiktok publisher requires TikTokCredentials")

        async def _post_tiktok(clip: Clip) -> str | None:
            return await post_tiktok(clip, creds)

        _post_tiktok.__name__ = "post_tiktok"
        return _post_tiktok
    raise UploadError(f"{platform.value} publisher is missing")
