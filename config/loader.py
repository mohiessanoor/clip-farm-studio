"""
What capabilities exist? 

Composition-root credential loading and subprocess environment scrubbing.

Secrets are extracted with ``os.environ.pop`` so they are removed from the process
environment before any provider or third-party SDK executes.
"""

import os
from pathlib import Path

from config.credentials import (
    ChatCredentials,
    FramingCredentials,
    InstagramCredentials,
    KickCredentials,
    RailCredentials,
    RenderCredentials,
    ScriptCredentials,
    SemanticCredentials,
    TikTokCredentials,
    TwitchCredentials,
    VisionCredentials,
    WorkerCredentials,
    YouTubeCredentials,
    YouTubeDataCredentials,
)

# HOME is the Unix home. Windows resolves home from USERPROFILE. Sockets on
# Windows look up their provider catalog through SYSTEMROOT. Secrets stay off this list.
_SUBPROCESS_ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "HOME",
    "TMPDIR",
    "USERPROFILE",
    "SYSTEMROOT",
)


class CredentialError(Exception):
    """A required credential is missing or empty in the process environment."""


def safe_subprocess_env() -> dict[str, str]:
    """Return a minimal environment allowlist for child media and download processes."""
    return {
        key: os.environ[key]
        for key in _SUBPROCESS_ENV_ALLOWLIST
        if key in os.environ
    }


def _pop_optional(name: str, *, fallback: str | None = None) -> str | None:
    primary = os.environ.pop(name, "").strip()
    secondary = os.environ.pop(fallback, "").strip() if fallback else ""
    chosen = primary or secondary
    return chosen or None


def _pop_required(name: str, *, fallback: str | None = None) -> str:
    value = _pop_optional(name, fallback=fallback)
    if value is None:
        raise CredentialError(f"{name} is not set")
    return value


_COOKIES_NAME = "youtube-cookies.txt"
_COOKIES_UNSET = object()
_youtube_cookies_file: Path | None | object = _COOKIES_UNSET


def youtube_cookies_file() -> Path | None:
    """Pop ``YOUTUBE_COOKIES_FILE`` once. Fall back to the config-dir Netscape jar."""
    global _youtube_cookies_file
    if _youtube_cookies_file is not _COOKIES_UNSET:
        return _youtube_cookies_file  # type: ignore[return-value]
    named = _pop_optional("YOUTUBE_COOKIES_FILE")
    if named:
        path = Path(named)
        _youtube_cookies_file = path if path.is_file() else None
        return _youtube_cookies_file  # type: ignore[return-value]
    config = (os.environ.get("CLIP_FARM_CONFIG_DIR") or "").strip()
    candidate = Path(config) / _COOKIES_NAME if config else Path(".upload-config") / _COOKIES_NAME
    _youtube_cookies_file = candidate if candidate.is_file() else None
    return _youtube_cookies_file  # type: ignore[return-value]


def load_script_credentials() -> ScriptCredentials:
    """Extract speech-to-text credentials from ``os.environ`` via ``pop``."""
    try:
        return ScriptCredentials(
            workers_ai_token=_pop_optional("WHISPER_LARGE_V3_TURBO"),
            cloudflare_account_id=_pop_optional("CLOUDFLARE_ACCOUNT_ID"),
            assemblyai_api_key=_pop_optional("UNIVERSAL_2"),
            gemini_api_key=_pop_optional("GEMINI_API_KEY"),
            deepseek_api_key=_pop_optional("DEEPSEEK", fallback="DEEPSEEK_API_KEY"),
        )
    except ValueError as exc:
        raise CredentialError(
            "Missing required script credentials: set at least one of "
            "WHISPER_LARGE_V3_TURBO (+ CLOUDFLARE_ACCOUNT_ID), UNIVERSAL_2, "
            "GEMINI_API_KEY, or DEEPSEEK"
        ) from exc


def load_semantic_credentials() -> SemanticCredentials:
    """Extract semantic credentials from ``os.environ`` via ``pop``."""
    gemini_api_key = _pop_optional("GEMINI_API_KEY")
    deepseek_api_key = _pop_optional("DEEPSEEK", fallback="DEEPSEEK_API_KEY")
    if gemini_api_key is None and deepseek_api_key is None:
        raise CredentialError("GEMINI_API_KEY or DEEPSEEK is not set")
    return SemanticCredentials(
        gemini_api_key=gemini_api_key,
        deepseek_api_key=deepseek_api_key,
    )


def load_chat_credentials() -> ChatCredentials:
    """Extract chat heatmap credentials from ``os.environ`` via ``pop``."""
    deepseek_api_key = _pop_optional("DEEPSEEK", fallback="DEEPSEEK_API_KEY")
    gemini_api_key = _pop_optional("GEMINI_API_KEY")
    if deepseek_api_key is None and gemini_api_key is None:
        raise CredentialError("DEEPSEEK or GEMINI_API_KEY is not set")
    return ChatCredentials(
        deepseek_api_key=deepseek_api_key,
        gemini_api_key=gemini_api_key,
    )


def load_vision_credentials() -> VisionCredentials:
    """Extract OpenRouter vision credentials from ``os.environ`` via ``pop``."""
    return VisionCredentials(openrouter_api_key=_pop_required("OPENROUTER"))


def load_framing_credentials() -> FramingCredentials:
    """Extract Gemini framing credentials from ``os.environ`` via ``pop``."""
    return FramingCredentials(gemini_api_key=_pop_required("GEMINI_API_KEY"))


def load_youtube_credentials() -> YouTubeCredentials:
    """Extract YouTube upload credentials from ``os.environ`` via ``pop``."""
    refresh_token = _pop_optional("YOUTUBE_REFRESH_TOKEN")
    client_file = _pop_optional("YOUTUBE_CLIENT_FILE")
    if refresh_token is None:
        raise CredentialError("YOUTUBE_REFRESH_TOKEN is not set")
    if client_file is None:
        raise CredentialError("YOUTUBE_CLIENT_FILE is not set")
    return YouTubeCredentials(refresh_token=refresh_token, client_file=Path(client_file))


def load_instagram_credentials() -> InstagramCredentials:
    """Extract Instagram upload credentials from ``os.environ`` via ``pop``."""
    access_token = _pop_optional("INSTAGRAM_ACCESS_TOKEN")
    user_id = _pop_optional("INSTAGRAM_USER_ID")
    if access_token is None:
        raise CredentialError("INSTAGRAM_ACCESS_TOKEN is not set")
    if user_id is None:
        raise CredentialError("INSTAGRAM_USER_ID is not set")
    return InstagramCredentials(access_token=access_token, user_id=user_id)


def load_tiktok_credentials() -> TikTokCredentials:
    """Extract TikTok upload session directory from ``os.environ`` via ``pop``."""
    session_dir = _pop_required("UPLOAD_SESSION_DIR")
    return TikTokCredentials(session_dir=Path(session_dir))


def _pop_workshop_credentials() -> RenderCredentials | None:
    """Pop all workshop secrets once from ``os.environ`` into a ``RenderCredentials`` pack."""
    workers_ai_token = _pop_optional("WHISPER_LARGE_V3_TURBO")
    cloudflare_account_id = _pop_optional("CLOUDFLARE_ACCOUNT_ID")
    assemblyai_api_key = _pop_optional("UNIVERSAL_2")
    gemini_api_key = _pop_optional("GEMINI_API_KEY")
    deepseek_api_key = _pop_optional("DEEPSEEK", fallback="DEEPSEEK_API_KEY")
    openrouter_api_key = _pop_optional("OPENROUTER")

    try:
        script = ScriptCredentials(
            workers_ai_token=workers_ai_token,
            cloudflare_account_id=cloudflare_account_id,
            assemblyai_api_key=assemblyai_api_key,
            gemini_api_key=gemini_api_key,
            deepseek_api_key=deepseek_api_key,
        )
    except ValueError:
        return None
    return RenderCredentials(
        script=script,
        semantic=(
            SemanticCredentials(
                gemini_api_key=gemini_api_key,
                deepseek_api_key=deepseek_api_key,
            )
            if gemini_api_key is not None or deepseek_api_key is not None
            else None
        ),
        chat=(
            ChatCredentials(
                deepseek_api_key=deepseek_api_key,
                gemini_api_key=gemini_api_key,
            )
            if deepseek_api_key is not None or gemini_api_key is not None
            else None
        ),
        vision=(
            VisionCredentials(openrouter_api_key=openrouter_api_key)
            if openrouter_api_key is not None
            else None
        ),
        framing=(
            FramingCredentials(gemini_api_key=gemini_api_key)
            if gemini_api_key is not None
            else None
        ),
    )


def load_render_credentials() -> RenderCredentials:
    """Pop all workshop secrets once at the render CLI composition root."""
    creds = _pop_workshop_credentials()
    if creds is None:
        raise CredentialError(
            "Missing required script credentials: set at least one of "
            "WHISPER_LARGE_V3_TURBO (+ CLOUDFLARE_ACCOUNT_ID), UNIVERSAL_2, "
            "GEMINI_API_KEY, or DEEPSEEK"
        )
    return creds


def load_worker_credentials() -> WorkerCredentials:
    """Pop all workshop, upload, and rail secrets once at the worker composition root."""
    render_creds = _pop_workshop_credentials()
    youtube_refresh_token = _pop_optional("YOUTUBE_REFRESH_TOKEN")
    youtube_client_file = _pop_optional("YOUTUBE_CLIENT_FILE")
    instagram_access_token = _pop_optional("INSTAGRAM_ACCESS_TOKEN")
    instagram_user_id = _pop_optional("INSTAGRAM_USER_ID")
    upload_session_dir = _pop_optional("UPLOAD_SESSION_DIR")
    database_url = _pop_optional("DATABASE_URL")
    redis_url = _pop_optional("REDIS_URL")

    youtube_creds = (
        YouTubeCredentials(
            refresh_token=youtube_refresh_token,
            client_file=Path(youtube_client_file),
        )
        if youtube_refresh_token is not None and youtube_client_file is not None
        else None
    )
    instagram_creds = (
        InstagramCredentials(
            access_token=instagram_access_token,
            user_id=instagram_user_id,
        )
        if instagram_access_token is not None and instagram_user_id is not None
        else None
    )
    tiktok_creds = (
        TikTokCredentials(session_dir=Path(upload_session_dir))
        if upload_session_dir is not None
        else None
    )
    rail_creds = (
        RailCredentials(database_url=database_url, redis_url=redis_url)
        if database_url is not None or redis_url is not None
        else None
    )
    return WorkerCredentials(
        render=render_creds,
        youtube=youtube_creds,
        instagram=instagram_creds,
        tiktok=tiktok_creds,
        rail=rail_creds,
    )


def load_twitch_credentials() -> TwitchCredentials:
    """Pop the Helix secret. The worker loader does not call this."""
    try:
        return TwitchCredentials(
            client_id=_pop_required("TWITCH_CLIENT_ID"),
            access_token=_pop_required("TWITCH_ACCESS_TOKEN"),
        )
    except ValueError as exc:
        raise CredentialError("TWITCH_CLIENT_ID and TWITCH_ACCESS_TOKEN are required") from exc


def load_youtube_data_credentials() -> YouTubeDataCredentials:
    """Pop the Data API key. This is not the upload refresh token."""
    try:
        return YouTubeDataCredentials(api_key=_pop_required("YOUTUBE_API_KEY"))
    except ValueError as exc:
        raise CredentialError("YOUTUBE_API_KEY is not set") from exc


def load_kick_credentials() -> KickCredentials:
    """Pop the Kick public-API token. The worker loader does not call this."""
    try:
        return KickCredentials(access_token=_pop_required("KICK_ACCESS_TOKEN"))
    except ValueError as exc:
        raise CredentialError("KICK_ACCESS_TOKEN is not set") from exc


def load_discovery_credentials() -> tuple[TwitchCredentials, YouTubeDataCredentials, KickCredentials]:
    """Pop every discovery secret. One missing key fails the process."""
    return (
        load_twitch_credentials(),
        load_youtube_data_credentials(),
        load_kick_credentials(),
    )
