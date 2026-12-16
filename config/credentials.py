"""

capability models.

Narrow, frozen credential dataclasses scoped to individual provider responsibilities.

Secret fields use ``field(repr=False)`` so credentials cannot leak into logs or tracebacks.
No single global settings container exists; each provider receives only its own credentials.
"""

from dataclasses import dataclass, field
from pathlib import Path


def _has_value(value: str | None) -> bool:
    return bool(value and value.strip())


@dataclass(frozen=True)
class ScriptCredentials:
    """Scoped credentials for speech-to-text ears in ``workshop/script.py``."""

    workers_ai_token: str | None = field(default=None, repr=False)
    cloudflare_account_id: str | None = field(default=None, repr=False)
    assemblyai_api_key: str | None = field(default=None, repr=False)
    gemini_api_key: str | None = field(default=None, repr=False)
    deepseek_api_key: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        workers_ready = _has_value(self.workers_ai_token) and _has_value(
            self.cloudflare_account_id
        )
        if not (
            workers_ready
            or _has_value(self.assemblyai_api_key)
            or _has_value(self.gemini_api_key)
            or _has_value(self.deepseek_api_key)
        ):
            raise ValueError(
                "ScriptCredentials requires at least one complete ear credential"
            )


@dataclass(frozen=True)
class SemanticCredentials:
    """Scoped credentials for semantic passage extraction (Gemini primary, DeepSeek fallback)."""

    gemini_api_key: str | None = field(default=None, repr=False)
    deepseek_api_key: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not (_has_value(self.gemini_api_key) or _has_value(self.deepseek_api_key)):
            raise ValueError(
                "SemanticCredentials requires at least one of gemini_api_key or deepseek_api_key"
            )


@dataclass(frozen=True)
class ChatCredentials:
    """Scoped credentials for chat peak detection (DeepSeek primary, Gemini fallback)."""

    deepseek_api_key: str | None = field(default=None, repr=False)
    gemini_api_key: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not (_has_value(self.deepseek_api_key) or _has_value(self.gemini_api_key)):
            raise ValueError(
                "ChatCredentials requires at least one of deepseek_api_key or gemini_api_key"
            )


@dataclass(frozen=True)
class VisionCredentials:
    """Scoped credentials for OpenRouter Qwen3-VL frame naming."""

    openrouter_api_key: str = field(repr=False)

    def __post_init__(self) -> None:
        if not _has_value(self.openrouter_api_key):
            raise ValueError("VisionCredentials requires openrouter_api_key")


@dataclass(frozen=True)
class FramingCredentials:
    """Scoped credentials for Gemini post-cut framing nudges."""

    gemini_api_key: str = field(repr=False)

    def __post_init__(self) -> None:
        if not _has_value(self.gemini_api_key):
            raise ValueError("FramingCredentials requires gemini_api_key")


@dataclass(frozen=True)
class YouTubeCredentials:
    """Scoped credentials for YouTube Data API resumable uploads."""

    refresh_token: str = field(repr=False)
    client_file: Path

    def __post_init__(self) -> None:
        if not _has_value(self.refresh_token):
            raise ValueError("YouTubeCredentials requires refresh_token")


@dataclass(frozen=True)
class InstagramCredentials:
    """Scoped credentials for Instagram Graph Content Publishing API."""

    access_token: str = field(repr=False)
    user_id: str

    def __post_init__(self) -> None:
        if not _has_value(self.access_token):
            raise ValueError("InstagramCredentials requires access_token")
        if not _has_value(self.user_id):
            raise ValueError("InstagramCredentials requires user_id")


@dataclass(frozen=True)
class TwitchCredentials:
    """Scoped credentials for the Twitch discovery provider. Not a gateway route."""

    client_id: str = field(repr=False)
    access_token: str = field(repr=False)

    def __post_init__(self) -> None:
        if not _has_value(self.client_id) or not _has_value(self.access_token):
            raise ValueError("TwitchCredentials requires client_id and access_token")


@dataclass(frozen=True)
class YouTubeDataCredentials:
    """API key for the YouTube Data API. The upload token is a different credential."""

    api_key: str = field(repr=False)

    def __post_init__(self) -> None:
        if not _has_value(self.api_key):
            raise ValueError("YouTubeDataCredentials requires api_key")


@dataclass(frozen=True)
class KickCredentials:
    """App access token for Kick's public API."""

    access_token: str = field(repr=False)

    def __post_init__(self) -> None:
        if not _has_value(self.access_token):
            raise ValueError("KickCredentials requires access_token")


@dataclass(frozen=True)
class TikTokCredentials:
    """Scoped session configuration for TikTok browser uploads."""

    session_dir: Path

#a result returned by composition root is not global settings object. The security rule isn't "never group credentials in a return value"—it's "never pass the bundle into a provider.
@dataclass(frozen=True)
class RenderCredentials:
    """Composition-root pack of workshop credentials. Unpacked before calling providers."""

    script: ScriptCredentials
    semantic: SemanticCredentials | None = None
    chat: ChatCredentials | None = None
    vision: VisionCredentials | None = None
    framing: FramingCredentials | None = None


@dataclass(frozen=True)
class RailCredentials:
    """Scoped Postgres and Redis connection URLs for the RQ worker."""

    database_url: str | None = field(default=None, repr=False)
    redis_url: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not (_has_value(self.database_url) or _has_value(self.redis_url)):
            raise ValueError("RailCredentials requires at least one of database_url or redis_url")


@dataclass(frozen=True)
class WorkerCredentials:
    """Composition-root pack of cook, upload, and rail credentials for the RQ worker."""

    render: RenderCredentials | None = None
    youtube: YouTubeCredentials | None = None
    instagram: InstagramCredentials | None = None
    tiktok: TikTokCredentials | None = None
    rail: RailCredentials | None = None
