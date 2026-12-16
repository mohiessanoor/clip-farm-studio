"""
Make it impossible for a coding agent to bypass aigateway.py or couple it to domain policy without breaking CI.
Stage 4.5, proof 2: the gateway is a switchboard, and the only one.

These edges sit next to `test_aigateway.py`. They do not stub the gateway away: the only
fake is the wire (`httpx.request`) or the vendor client constructor.

Most projects test behaviour. Mature projects test architecture.
"""

import ast
from pathlib import Path

import httpx
import pytest

from aigateway import GatewayError, exchange
from config.credentials import ScriptCredentials, SemanticCredentials, VisionCredentials

_REPO_ROOT = Path(__file__).resolve().parents[2]
_AI_SDK_MODULES = {"google.genai", "google.generativeai", "openai", "assemblyai", "anthropic"}
_HTTP_CLIENT_MODULES = {"httpx", "requests", "aiohttp", "urllib.request", "http.client"}
# SPEC: YouTube, Graph, and TikTok stay on their publishers.
# A discovery provider owns its platform client. That client is not a billed model call.
_OWN_HTTP_CLIENTS = {
    "upload/youtube.py",
    "upload/instagram.py",
    "upload/tiktok.py",
    "discovery/twitch.py",
    "discovery/youtube.py",
    "discovery/kick.py",
    # Stage 6.5 cadence posts to the local till upload door — not a billed model call.
    "cadence/request.py",
    "cadence/__main__.py",
    # Local laptop Qwen (Ollama localhost) — not a billed remote vendor.
    "local_qwen/__init__.py",
}
_VENDOR_HOSTS = (
    "api.deepseek.com",
    "openrouter.ai",
    "api.assemblyai.com",
    "api.cloudflare.com",
    "generativelanguage.googleapis.com",
)
_SKIPPED_DIRS = {"tests", "__pycache__", ".mypy_cache", ".pytest_cache", ".venv", "venv", "out"}


class _Reply:
    def __init__(self, status_code: int, body: object) -> None:
        self.status_code = status_code
        self._body = body

    def json(self) -> object:
        return self._body


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.add(node.module.split(".")[0])
            for alias in node.names:
                names.add(f"{node.module}.{alias.name}")
    return names


def _shipped_modules() -> list[Path]:
    modules = [
        path
        for path in _REPO_ROOT.rglob("*.py")
        if not (set(path.relative_to(_REPO_ROOT).parts) & _SKIPPED_DIRS)
        and "aigateway" not in path.relative_to(_REPO_ROOT).parts
    ]
    assert modules, f"expected shipped python modules under {_REPO_ROOT}"
    return modules


def test_an_unknown_route_is_refused_before_any_wire_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "aigateway.routes.httpx.request", lambda *_a, **_k: pytest.fail("unknown route must not POST")
    )
    with pytest.raises(GatewayError, match="unknown route: carrier_pigeon"):
        exchange("carrier_pigeon", "any", {}, VisionCredentials(openrouter_api_key="k"))


def test_a_busy_vendor_surfaces_its_status_and_never_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "or-secret-must-not-leak"
    monkeypatch.setattr(
        "aigateway.routes.httpx.request",
        lambda *_a, **_k: _Reply(429, {"error": {"message": f"slow down for {secret}"}}),
    )
    with pytest.raises(GatewayError) as caught:
        exchange(
            "openrouter",
            "qwen/qwen3-vl-8b-instruct",
            {"messages": []},
            VisionCredentials(openrouter_api_key=secret),
        )
    assert caught.value.status == 429
    assert "429" in str(caught.value)
    assert "slow down" in str(caught.value)
    assert secret not in str(caught.value)


def test_a_transport_exception_echoing_a_secret_is_redacted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "or-transport-secret-999"

    def boom(*_args: object, **_kwargs: object) -> object:
        raise httpx.ConnectError(f"failed with header Bearer {secret}")

    monkeypatch.setattr("aigateway.routes.httpx.request", boom)
    with pytest.raises(GatewayError) as caught:
        exchange(
            "openrouter",
            "qwen/qwen3-vl-8b-instruct",
            {"messages": []},
            VisionCredentials(openrouter_api_key=secret),
        )
    assert secret not in str(caught.value)
    assert "[REDACTED]" in str(caught.value)


def test_a_credential_without_the_vendor_key_never_reaches_the_wire(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "aigateway.routes.httpx.request", lambda *_a, **_k: pytest.fail("no key means no request")
    )
    with pytest.raises(TypeError, match="openrouter requires VisionCredentials"):
        exchange("openrouter", "m", {}, ScriptCredentials(gemini_api_key="other-vendor"))
    with pytest.raises(GatewayError, match="missing deepseek credential"):
        exchange("deepseek_chat", "m", {}, SemanticCredentials(gemini_api_key="other-vendor"))


def test_the_gateway_forwards_every_call_it_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The 40 / 15 s gate is the vision provider's. The gateway neither caps nor spaces."""
    calls: list[str] = []

    def fake_request(_method: str, url: str, **_kwargs: object) -> _Reply:
        calls.append(url)
        return _Reply(200, {"choices": [{"message": {"content": "ok"}}]})

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    monkeypatch.setattr("aigateway.gemini.time.sleep", lambda *_a: pytest.fail("gateway must not pace"))
    creds = VisionCredentials(openrouter_api_key="k")
    for _ in range(50):
        reply = exchange("openrouter", "m", {"messages": []}, creds)
        assert reply.text == "ok"
    assert len(calls) == 50


def test_the_gateway_does_not_import_workshop_or_domain_policy() -> None:
    imported: set[str] = set()
    for path in (_REPO_ROOT / "aigateway").rglob("*.py"):
        imported |= _imported_modules(path)
    assert not imported & {
        "workshop",
        "domain",
        "ledger",
        "rail",
        "door",
        "discovery",
        "envfile",
        "config.env",
    }


def test_the_gateway_has_no_discovery_platform_route() -> None:
    routes = _REPO_ROOT / "aigateway" / "routes.py"
    assert routes.is_file()
    source = routes.read_text(encoding="utf-8")
    for name in ("twitch", "kick", "helix"):
        assert f'"{name}"' not in source
        assert f"'{name}'" not in source
    # youtube billed model routes may exist; discovery Data API must not.
    assert "youtube_data" not in source
    assert "googleapis.com/youtube" not in source


def test_no_other_shipped_module_imports_a_vendor_sdk() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _shipped_modules():
        rel = path.relative_to(_REPO_ROOT).as_posix()
        imported = _imported_modules(path)
        banned = _AI_SDK_MODULES if rel in _OWN_HTTP_CLIENTS else (_AI_SDK_MODULES | _HTTP_CLIENT_MODULES)
        leaked = sorted(imported & banned)
        if leaked:
            offenders[rel] = leaked
    assert offenders == {}


def test_no_other_shipped_module_names_a_billed_vendor_host() -> None:
    offenders: dict[str, list[str]] = {}
    for path in _shipped_modules():
        rel = path.relative_to(_REPO_ROOT).as_posix()
        source = path.read_text(encoding="utf-8")
        hosts = [host for host in _VENDOR_HOSTS if host in source]
        if hosts:
            offenders[rel] = hosts
    assert offenders == {}


def test_a_failed_gemini_generate_still_deletes_the_remote_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    deleted: list[str] = []

    class _Uploaded:
        name = "files/abc"

    class _Files:
        def upload(self, **_kwargs: object) -> _Uploaded:
            return _Uploaded()

        def delete(self, *, name: str) -> None:
            deleted.append(name)

    class _Models:
        def generate_content(self, **_kwargs: object) -> object:
            raise RuntimeError("503 overloaded")

    class _Client:
        files = _Files()
        models = _Models()

    monkeypatch.setattr("aigateway.gemini.genai.Client", lambda **_kwargs: _Client())
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"clip")
    with pytest.raises(GatewayError, match="503 overloaded"):
        exchange(
            "gemini_generate",
            "gemini-2.5-flash",
            {
                "path": str(clip),
                "mime_type": "video/mp4",
                "system_instruction": "look",
                "response_mime_type": "application/json",
            },
            ScriptCredentials(gemini_api_key="g-key"),
        )
    assert deleted == ["files/abc"]
