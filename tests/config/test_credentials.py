"""Unit tests for scoped credentials, env-popping loader, and subprocess env scrubbing."""

import ast
import os
import subprocess
from pathlib import Path

import pytest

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
from config.loader import (
    CredentialError,
    load_chat_credentials,
    load_discovery_credentials,
    load_framing_credentials,
    load_instagram_credentials,
    load_render_credentials,
    load_script_credentials,
    load_semantic_credentials,
    load_tiktok_credentials,
    load_vision_credentials,
    load_worker_credentials,
    load_youtube_credentials,
    safe_subprocess_env,
)
from workshop.acquire import acquire_url
from workshop.probe import read_ffprobe
from aigateway.gemini import _gemini_client


def test_empty_credential_objects_are_refused() -> None:
    with pytest.raises(ValueError, match="ScriptCredentials"):
        ScriptCredentials()
    with pytest.raises(ValueError, match="ScriptCredentials"):
        ScriptCredentials(gemini_api_key="   ", deepseek_api_key="")
    with pytest.raises(ValueError, match="ScriptCredentials"):
        ScriptCredentials(workers_ai_token="token-without-account")
    with pytest.raises(ValueError, match="ScriptCredentials"):
        ScriptCredentials(cloudflare_account_id="account-without-token")
    with pytest.raises(ValueError, match="ScriptCredentials"):
        ScriptCredentials(workers_ai_token="tok", cloudflare_account_id="   ")
    assert ScriptCredentials(
        workers_ai_token="token-only", gemini_api_key="complete-ear"
    ).gemini_api_key == "complete-ear"
    with pytest.raises(ValueError, match="SemanticCredentials"):
        SemanticCredentials()
    with pytest.raises(ValueError, match="SemanticCredentials"):
        SemanticCredentials(gemini_api_key="", deepseek_api_key="  ")
    with pytest.raises(ValueError, match="ChatCredentials"):
        ChatCredentials()
    with pytest.raises(ValueError, match="ChatCredentials"):
        ChatCredentials(deepseek_api_key=" ", gemini_api_key="")
    with pytest.raises(ValueError, match="VisionCredentials"):
        VisionCredentials(openrouter_api_key="")
    with pytest.raises(ValueError, match="VisionCredentials"):
        VisionCredentials(openrouter_api_key="   ")
    with pytest.raises(ValueError, match="FramingCredentials"):
        FramingCredentials(gemini_api_key="")
    with pytest.raises(ValueError, match="FramingCredentials"):
        FramingCredentials(gemini_api_key="   ")
    with pytest.raises(ValueError, match="YouTubeCredentials"):
        YouTubeCredentials(refresh_token="", client_file=Path("client.json"))
    with pytest.raises(ValueError, match="YouTubeCredentials"):
        YouTubeCredentials(refresh_token="   ", client_file=Path("client.json"))
    with pytest.raises(ValueError, match="InstagramCredentials"):
        InstagramCredentials(access_token="", user_id="ig-user")
    with pytest.raises(ValueError, match="InstagramCredentials"):
        InstagramCredentials(access_token="   ", user_id="ig-user")
    with pytest.raises(ValueError, match="InstagramCredentials"):
        InstagramCredentials(access_token="token", user_id="")
    with pytest.raises(ValueError, match="InstagramCredentials"):
        InstagramCredentials(access_token="token", user_id="   ")
    with pytest.raises(ValueError, match="RailCredentials"):
        RailCredentials()
    with pytest.raises(ValueError, match="RailCredentials"):
        RailCredentials(database_url="  ", redis_url="")


def test_repr_never_leaks_secrets(tmp_path: Path) -> None:
    secret_values = {
        "workers": "secret-workers-token-999",
        "account": "secret-cf-account-888",
        "assembly": "secret-assembly-key-777",
        "gemini": "secret-gemini-key-666",
        "deepseek": "secret-deepseek-key-555",
        "openrouter": "secret-openrouter-key-444",
        "yt_refresh": "secret-yt-refresh-333",
        "ig_token": "secret-ig-token-222",
        "db_url": "postgresql://user:secret-pg-pass@127.0.0.1:5434/db",
        "redis_url": "redis://:secret-redis-pass@127.0.0.1:6379/0",
    }
    script = ScriptCredentials(
        workers_ai_token=secret_values["workers"],
        cloudflare_account_id=secret_values["account"],
        assemblyai_api_key=secret_values["assembly"],
        gemini_api_key=secret_values["gemini"],
        deepseek_api_key=secret_values["deepseek"],
    )
    semantic = SemanticCredentials(
        gemini_api_key=secret_values["gemini"],
        deepseek_api_key=secret_values["deepseek"],
    )
    chat = ChatCredentials(
        deepseek_api_key=secret_values["deepseek"],
        gemini_api_key=secret_values["gemini"],
    )
    vision = VisionCredentials(openrouter_api_key=secret_values["openrouter"])
    framing = FramingCredentials(gemini_api_key=secret_values["gemini"])
    youtube = YouTubeCredentials(
        refresh_token=secret_values["yt_refresh"],
        client_file=tmp_path / "client.json",
    )
    instagram = InstagramCredentials(
        access_token=secret_values["ig_token"],
        user_id="ig-user-42",
    )
    tiktok = TikTokCredentials(session_dir=tmp_path)
    render_pack = RenderCredentials(
        script=script,
        semantic=semantic,
        chat=chat,
        vision=vision,
        framing=framing,
    )
    rail = RailCredentials(
        database_url=secret_values["db_url"],
        redis_url=secret_values["redis_url"],
    )
    worker_pack = WorkerCredentials(
        render=render_pack,
        youtube=youtube,
        instagram=instagram,
        tiktok=tiktok,
        rail=rail,
    )
    for creds in (
        script,
        semantic,
        chat,
        vision,
        framing,
        youtube,
        instagram,
        tiktok,
        rail,
        render_pack,
        worker_pack,
    ):
        rendered = repr(creds)
        for secret in secret_values.values():
            assert secret not in rendered


def test_loading_pops_secrets_from_os_environ(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "pop-gemini-secret")
    monkeypatch.setenv("DEEPSEEK", "pop-deepseek-secret")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "pop-deepseek-fallback")
    monkeypatch.setenv("WHISPER_LARGE_V3_TURBO", "pop-workers-secret")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "pop-account-secret")
    monkeypatch.setenv("UNIVERSAL_2", "pop-assembly-secret")

    script_creds = load_script_credentials()
    assert script_creds.gemini_api_key == "pop-gemini-secret"
    assert script_creds.deepseek_api_key == "pop-deepseek-secret"
    assert script_creds.workers_ai_token == "pop-workers-secret"
    assert script_creds.cloudflare_account_id == "pop-account-secret"
    assert script_creds.assemblyai_api_key == "pop-assembly-secret"
    for var in (
        "GEMINI_API_KEY",
        "DEEPSEEK",
        "DEEPSEEK_API_KEY",
        "WHISPER_LARGE_V3_TURBO",
        "CLOUDFLARE_ACCOUNT_ID",
        "UNIVERSAL_2",
    ):
        assert var not in os.environ

    monkeypatch.setenv("OPENROUTER", "pop-openrouter-secret")
    vision_creds = load_vision_credentials()
    assert vision_creds.openrouter_api_key == "pop-openrouter-secret"
    assert "OPENROUTER" not in os.environ

    monkeypatch.setenv("GEMINI_API_KEY", "pop-framing-secret")
    framing_creds = load_framing_credentials()
    assert framing_creds.gemini_api_key == "pop-framing-secret"
    assert "GEMINI_API_KEY" not in os.environ

    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "pop-yt-secret")
    monkeypatch.setenv("YOUTUBE_CLIENT_FILE", str(tmp_path / "yt.json"))
    yt_creds = load_youtube_credentials()
    assert yt_creds.refresh_token == "pop-yt-secret"
    assert "YOUTUBE_REFRESH_TOKEN" not in os.environ
    assert "YOUTUBE_CLIENT_FILE" not in os.environ

    monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "pop-ig-secret")
    monkeypatch.setenv("INSTAGRAM_USER_ID", "user-1")
    ig_creds = load_instagram_credentials()
    assert ig_creds.access_token == "pop-ig-secret"
    assert "INSTAGRAM_ACCESS_TOKEN" not in os.environ
    assert "INSTAGRAM_USER_ID" not in os.environ

    monkeypatch.setenv("UPLOAD_SESSION_DIR", str(tmp_path))
    tt_creds = load_tiktok_credentials()
    assert tt_creds.session_dir == tmp_path
    assert "UPLOAD_SESSION_DIR" not in os.environ


def test_missing_required_credentials_name_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "WHISPER_LARGE_V3_TURBO",
        "CLOUDFLARE_ACCOUNT_ID",
        "UNIVERSAL_2",
        "GEMINI_API_KEY",
        "DEEPSEEK",
        "DEEPSEEK_API_KEY",
        "OPENROUTER",
        "YOUTUBE_REFRESH_TOKEN",
        "YOUTUBE_CLIENT_FILE",
        "INSTAGRAM_ACCESS_TOKEN",
        "INSTAGRAM_USER_ID",
        "UPLOAD_SESSION_DIR",
    ):
        monkeypatch.delenv(var, raising=False)

    with pytest.raises(CredentialError, match="GEMINI_API_KEY"):
        load_script_credentials()
    with pytest.raises(CredentialError, match="GEMINI_API_KEY"):
        load_semantic_credentials()
    with pytest.raises(CredentialError, match="DEEPSEEK"):
        load_chat_credentials()
    with pytest.raises(CredentialError, match="OPENROUTER"):
        load_vision_credentials()
    with pytest.raises(CredentialError, match="GEMINI_API_KEY"):
        load_framing_credentials()
    with pytest.raises(CredentialError, match="YOUTUBE_REFRESH_TOKEN"):
        load_youtube_credentials()
    with pytest.raises(CredentialError, match="INSTAGRAM_ACCESS_TOKEN"):
        load_instagram_credentials()
    with pytest.raises(CredentialError, match="UPLOAD_SESSION_DIR"):
        load_tiktok_credentials()


def test_render_and_worker_loaders_pop_all_secrets(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "shared-gemini")
    monkeypatch.setenv("DEEPSEEK", "shared-deepseek")
    monkeypatch.setenv("OPENROUTER", "shared-openrouter")

    creds = load_render_credentials()
    assert isinstance(creds, RenderCredentials)
    assert creds.script.gemini_api_key == "shared-gemini"
    assert creds.semantic is not None and creds.semantic.gemini_api_key == "shared-gemini"
    assert creds.chat is not None and creds.chat.deepseek_api_key == "shared-deepseek"
    assert creds.vision is not None and creds.vision.openrouter_api_key == "shared-openrouter"
    assert creds.framing is not None and creds.framing.gemini_api_key == "shared-gemini"
    assert "GEMINI_API_KEY" not in os.environ
    assert "DEEPSEEK" not in os.environ
    assert "OPENROUTER" not in os.environ

    monkeypatch.setenv("GEMINI_API_KEY", "worker-gemini")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "worker-yt")
    monkeypatch.setenv("YOUTUBE_CLIENT_FILE", str(tmp_path / "yt.json"))
    monkeypatch.setenv("INSTAGRAM_ACCESS_TOKEN", "worker-ig")
    monkeypatch.setenv("INSTAGRAM_USER_ID", "42")
    monkeypatch.setenv("UPLOAD_SESSION_DIR", str(tmp_path))
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:pw@127.0.0.1:5434/db")
    monkeypatch.setenv("REDIS_URL", "redis://:pw@127.0.0.1:6379/1")

    loaded = load_worker_credentials()
    assert isinstance(loaded, WorkerCredentials)
    assert loaded.render is not None and loaded.render.script.gemini_api_key == "worker-gemini"
    assert loaded.youtube is not None and loaded.youtube.refresh_token == "worker-yt"
    assert loaded.instagram is not None and loaded.instagram.access_token == "worker-ig"
    assert loaded.tiktok is not None and loaded.tiktok.session_dir == tmp_path
    assert loaded.rail is not None
    assert loaded.rail.database_url == "postgresql://u:pw@127.0.0.1:5434/db"
    assert loaded.rail.redis_url == "redis://:pw@127.0.0.1:6379/1"
    for var in (
        "GEMINI_API_KEY",
        "YOUTUBE_REFRESH_TOKEN",
        "YOUTUBE_CLIENT_FILE",
        "INSTAGRAM_ACCESS_TOKEN",
        "INSTAGRAM_USER_ID",
        "UPLOAD_SESSION_DIR",
        "DATABASE_URL",
        "REDIS_URL",
    ):
        assert var not in os.environ


def _imported_from_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                names.add(alias.name)
    return names


def test_providers_do_not_import_credential_packs() -> None:
    """Workshop and upload providers receive a narrow credential, not a composition-root pack."""
    forbidden = {"RenderCredentials", "WorkerCredentials"}
    # render.py is the cook door: it holds RenderCredentials and unpacks before each provider.
    allowed = {Path("workshop/render.py")}
    roots = [Path("workshop")]
    upload = Path("upload")
    if upload.is_dir():
        roots.append(upload)
    scanned = [path for root in roots for path in root.rglob("*.py") if path not in allowed]
    assert scanned, "expected provider modules under workshop/ or upload/"
    for path in scanned:
        leaked = forbidden & _imported_from_names(path)
        assert not leaked, f"{path.as_posix()} imports {sorted(leaked)}"


def _imported_top_level_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.add(node.module.split(".")[0])
    return names


def test_workshop_script_does_not_import_os_or_envfile() -> None:
    imported = _imported_top_level_modules(Path("workshop/script.py"))
    assert "os" not in imported
    assert "envfile" not in imported
    assert "config.env" not in imported
    rail_imported = _imported_top_level_modules(Path("rail/worker.py"))
    assert "os" not in rail_imported
    assert "envfile" not in rail_imported
    assert "config.env" not in rail_imported


def test_workshop_providers_do_not_import_os_or_envfile() -> None:
    providers = (
        "workshop/script.py",
        "workshop/semantic.py",
        "workshop/chat.py",
        "workshop/vision.py",
        "workshop/openrouter.py",
        "workshop/frame.py",
        "upload/youtube.py",
        "upload/instagram.py",
        "upload/tiktok.py",
        "upload/__init__.py",
    )
    for rel_path in providers:
        path = Path(rel_path)
        imported = _imported_top_level_modules(path)
        assert "os" not in imported, f"{rel_path} must not import os"
        assert "envfile" not in imported, f"{rel_path} must not import envfile"
        assert "config.env" not in imported, f"{rel_path} must not import config.env"
        source = path.read_text(encoding="utf-8")
        assert "RenderCredentials" not in source, f"{rel_path} must not take RenderCredentials"
        assert "WorkerCredentials" not in source, f"{rel_path} must not take WorkerCredentials"


def test_gemini_client_receives_explicit_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_client(**kwargs: object) -> object:
        seen.update(kwargs)
        return object()

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("aigateway.gemini.genai.Client", fake_client)
    _gemini_client("explicit-key-123")
    assert seen["api_key"] == "explicit-key-123"


def test_safe_subprocess_env_drops_studio_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", "/home/studio")
    monkeypatch.setenv("TMPDIR", "/tmp")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\studio")
    monkeypatch.setenv("SYSTEMROOT", r"C:\Windows")
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-leak")
    monkeypatch.setenv("DEEPSEEK", "must-not-leak")
    monkeypatch.setenv("OPENROUTER", "must-not-leak")
    monkeypatch.setenv("YOUTUBE_REFRESH_TOKEN", "must-not-leak")

    env = safe_subprocess_env()
    assert set(env).issubset({"PATH", "HOME", "TMPDIR", "USERPROFILE", "SYSTEMROOT"})
    assert env["PATH"] == "/usr/bin:/bin"
    assert env["HOME"] == "/home/studio"
    assert env["TMPDIR"] == "/tmp"
    assert env["USERPROFILE"] == r"C:\Users\studio"
    assert env["SYSTEMROOT"] == r"C:\Windows"
    assert "GEMINI_API_KEY" not in env
    assert "DEEPSEEK" not in env
    assert "OPENROUTER" not in env
    assert "YOUTUBE_REFRESH_TOKEN" not in env


def test_subprocesses_receive_scrubbed_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "must-not-leak-to-child")
    captured_envs: list[dict[str, str]] = []

    def fake_acquire_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        env = kwargs.get("env")
        assert isinstance(env, dict)
        captured_envs.append(env)
        if args[0] == "streamlink" and "--stream-url" in args:
            return subprocess.CompletedProcess(args, 0, "https://example.test/live.m3u8", "")
        written = args[args.index("-o") + 1] if args[0] == "streamlink" else args[-1]
        Path(written).write_bytes(b"clip")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("workshop.acquire.require_english_speech", lambda *_a, **_k: None)
    monkeypatch.setattr("workshop.acquire.subprocess.run", fake_acquire_run)
    acquire_url("https://www.twitch.tv/tyrone", tmp_path)

    def fake_probe_run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        env = kwargs.get("env")
        assert isinstance(env, dict)
        captured_envs.append(env)
        return subprocess.CompletedProcess(args, 0, '{"streams": [], "format": {}}', "")

    monkeypatch.setattr("workshop.probe.subprocess.run", fake_probe_run)
    read_ffprobe(tmp_path / "source.mp4")

    # streamlink check, streamlink capture, rebase ffmpeg, then ffprobe.
    assert len(captured_envs) == 4
    for env in captured_envs:
        assert "GEMINI_API_KEY" not in env
        assert set(env).issubset({"PATH", "HOME", "TMPDIR", "USERPROFILE", "SYSTEMROOT"})


def test_discovery_credentials_refuse_empty_and_pop_from_environ(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="TwitchCredentials"):
        TwitchCredentials(client_id="", access_token="tok")
    with pytest.raises(ValueError, match="YouTubeDataCredentials"):
        YouTubeDataCredentials(api_key="  ")
    with pytest.raises(ValueError, match="KickCredentials"):
        KickCredentials(access_token="")

    secret = "discovery-secret-twitch"
    creds = TwitchCredentials(client_id="cid", access_token=secret)
    assert secret not in repr(creds)

    monkeypatch.setenv("TWITCH_CLIENT_ID", "cid")
    monkeypatch.setenv("TWITCH_ACCESS_TOKEN", "tw-tok")
    monkeypatch.setenv("YOUTUBE_API_KEY", "yt-key")
    monkeypatch.setenv("KICK_ACCESS_TOKEN", "kick-tok")
    twitch, youtube, kick = load_discovery_credentials()
    assert twitch.access_token == "tw-tok"
    assert youtube.api_key == "yt-key"
    assert kick.access_token == "kick-tok"
    for var in (
        "TWITCH_CLIENT_ID",
        "TWITCH_ACCESS_TOKEN",
        "YOUTUBE_API_KEY",
        "KICK_ACCESS_TOKEN",
    ):
        assert var not in os.environ
