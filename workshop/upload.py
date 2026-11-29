"""The desk. YouTube calls videos.insert. Instagram calls Graph. TikTok calls its own module."""

import os
from collections.abc import Awaitable, Callable

from domain.clip import Clip
from domain.upload import Platform, UploadError

from workshop.tiktok import post_tiktok


async def post_youtube(clip: Clip) -> str | None:
    """videos.insert. A missing refresh token never opens the browser."""
    if not os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip():
        raise UploadError("YOUTUBE_REFRESH_TOKEN is not set")
    from workshop.youtube import publish_video

    return publish_video(clip)


async def post_instagram(clip: Clip) -> str | None:
    from workshop.instagram import publish_reel

    return publish_reel(clip)


def publisher_for(platform: Platform) -> Callable[[Clip], Awaitable[str | None]]:
    """The platform name picks who posts. The rail does not learn the host."""
    publishers = {
        Platform.YOUTUBE: post_youtube,
        Platform.INSTAGRAM: post_instagram,
        Platform.TIKTOK: post_tiktok,
    }
    try:
        return publishers[platform]
    except KeyError:
        raise UploadError(f"{platform.value} publisher is missing") from None
