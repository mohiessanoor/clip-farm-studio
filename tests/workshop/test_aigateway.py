"""The gateway owns the key, the client, and the reply text. It does not own the prompt."""

import ast
from pathlib import Path

import pytest

from aigateway import GatewayError, GatewayReply, exchange
from config.credentials import ScriptCredentials, SemanticCredentials, VisionCredentials


def test_deepseek_chat_returns_the_message_and_the_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    class _Reply:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {
                "choices": [{"message": {"content": '{"passages": []}'}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1},
            }

    def fake_request(method: str, url: str, **kwargs: object) -> _Reply:
        seen["method"] = method
        seen["url"] = url
        seen["headers"] = kwargs["headers"]
        seen["json"] = kwargs["json"]
        return _Reply()

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    reply = exchange(
        "deepseek_chat",
        "deepseek-flash",
        {"model": "deepseek-flash", "messages": [{"role": "user", "content": "hello"}]},
        SemanticCredentials(deepseek_api_key="deepseek-test"),
    )
    assert seen["method"] == "POST"
    assert seen["url"] == "https://api.deepseek.com/v1/chat/completions"
    headers = seen["headers"]
    assert isinstance(headers, dict)
    assert headers["Authorization"] == "Bearer deepseek-test"
    assert reply == GatewayReply(
        status=200,
        text='{"passages": []}',
        body={
            "choices": [{"message": {"content": '{"passages": []}'}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 1},
        },
        usage={"prompt_tokens": 3, "completion_tokens": 1},
    )


def test_workers_ai_posts_to_the_account_with_the_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    class _Reply:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"result": {"text": "spoken words"}}

    def fake_request(_method: str, url: str, **kwargs: object) -> _Reply:
        seen["url"] = url
        seen["headers"] = kwargs["headers"]
        seen["json"] = kwargs["json"]
        return _Reply()

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    reply = exchange(
        "workers_ai",
        "@cf/openai/whisper-large-v3-turbo",
        {"audio": "aGVsbG8="},
        ScriptCredentials(
            workers_ai_token="workers-token",
            cloudflare_account_id="account-1",
        ),
    )
    assert seen["url"] == (
        "https://api.cloudflare.com/client/v4/accounts/account-1"
        "/ai/run/@cf/openai/whisper-large-v3-turbo"
    )
    headers = seen["headers"]
    assert isinstance(headers, dict)
    assert headers["Authorization"] == "Bearer workers-token"
    assert seen["json"] == {"audio": "aGVsbG8="}
    assert reply.text == "spoken words"
    assert reply.body == {"result": {"text": "spoken words"}}


def test_openrouter_posts_with_bearer_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class _Reply:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"choices": [{"message": {"content": '{"text": "goal"}'}}]}

    def fake_request(method: str, url: str, **kwargs: object) -> _Reply:
        seen["method"] = method
        seen["url"] = url
        seen["headers"] = kwargs["headers"]
        seen["json"] = kwargs["json"]
        return _Reply()

    monkeypatch.setattr("aigateway.routes.httpx.request", fake_request)
    body = {"model": "qwen/qwen3-vl-8b-instruct", "messages": [{"role": "user", "content": "hi"}]}
    reply = exchange(
        "openrouter",
        "qwen/qwen3-vl-8b-instruct",
        body,
        VisionCredentials(openrouter_api_key="or-secret"),
    )
    assert seen["method"] == "POST"
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions"
    headers = seen["headers"]
    assert isinstance(headers, dict)
    assert headers["Authorization"] == "Bearer or-secret"
    assert seen["json"] == body
    assert reply.text == '{"text": "goal"}'


def test_gemini_batch_returns_inline_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class _State:
        name = "JOB_STATE_SUCCEEDED"

    class _Job:
        name = "batches/1"
        state = _State()
        dest = type(
            "Dest",
            (),
            {
                "inlined_responses": [
                    type(
                        "Inline",
                        (),
                        {
                            "response": type("Reply", (), {"text": '{"passages": []}'})(),
                            "error": None,
                        },
                    )()
                ]
            },
        )()

    class _Batches:
        def create(self, model: str, src: object, config: object = None) -> _Job:
            seen["model"] = model
            seen["src"] = src
            return _Job()

    def fake_client(api_key: str) -> object:
        seen["api_key"] = api_key
        return type("Client", (), {"batches": _Batches()})()

    monkeypatch.setattr("aigateway.gemini._gemini_client", fake_client)
    request: dict[str, object] = {"contents": [{"parts": [{"text": "hello"}]}]}
    reply = exchange(
        "gemini_batch",
        "gemini-3.1-flash-lite",
        request,
        SemanticCredentials(gemini_api_key="gem-key"),
    )
    assert seen["api_key"] == "gem-key"
    assert seen["model"] == "gemini-3.1-flash-lite"
    assert seen["src"] == [request]
    assert reply.text == '{"passages": []}'


def test_a_closed_batch_door_asks_the_same_model_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Batch create is refused before the body is read. The same model still answers."""
    seen: dict[str, object] = {}

    class _Models:
        def generate_content(self, model: str, contents: object, config: object = None) -> object:
            seen["model"] = model
            seen["contents"] = contents
            seen["config"] = config
            return type("Reply", (), {"text": '{"passages": []}'})()

    class _Batches:
        def create(self, model: str, src: object) -> object:
            raise RuntimeError(
                "400 FAILED_PRECONDITION. {'error': {'code': 400, 'message': 'Precondition check failed.', 'status': 'FAILED_PRECONDITION'}}"
            )

    monkeypatch.setattr(
        "aigateway.gemini._gemini_client",
        lambda _key: type("Client", (), {"batches": _Batches(), "models": _Models()})(),
    )
    request: dict[str, object] = {
        "contents": [{"parts": [{"text": "hello"}], "role": "user"}],
        "config": {"system_instruction": "Name passages.", "response_mime_type": "application/json"},
    }
    reply = exchange(
        "gemini_batch",
        "gemini-3.1-flash-lite",
        request,
        SemanticCredentials(gemini_api_key="gem-key"),
    )
    assert seen["model"] == "gemini-3.1-flash-lite"
    assert seen["contents"] == request["contents"]
    config = seen["config"]
    assert getattr(config, "system_instruction", None) == "Name passages."
    assert getattr(config, "response_mime_type", None) == "application/json"
    assert reply.text == '{"passages": []}'


def test_gemini_batch_poll_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Running:
        name = "batches/stuck"
        state = type("State", (), {"name": "JOB_STATE_RUNNING"})()

    class _Batches:
        def create(self, model: str, src: object) -> _Running:
            return _Running()

        def get(self, name: str) -> _Running:
            return _Running()

    ticks = iter([0.0, 3601.0])
    monkeypatch.setattr("aigateway.gemini._gemini_client", lambda _k: type("C", (), {"batches": _Batches()})())
    monkeypatch.setattr("aigateway.gemini.time.monotonic", lambda: next(ticks))
    monkeypatch.setattr("aigateway.gemini.time.sleep", lambda _s: pytest.fail("timed out before sleep"))
    with pytest.raises(GatewayError, match="batch timed out"):
        exchange(
            "gemini_batch",
            "gemini-3.1-flash-lite",
            {"contents": []},
            SemanticCredentials(gemini_api_key="gem-key"),
        )


def test_the_gateway_does_not_read_the_process_environment() -> None:
    gateway_files = sorted((Path(__file__).resolve().parents[2] / "aigateway").rglob("*.py"))
    assert gateway_files
    source = "\n".join(path.read_text(encoding="utf-8") for path in gateway_files)
    assert "os.environ" not in source
    assert "envfile" not in source
    imported: set[str] = set()
    for path in gateway_files:
        imported |= _imported(path)
    assert "os" not in imported
    assert "config.env" not in imported


def test_billed_providers_do_not_import_vendor_clients() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    ai_sdks = {"google.genai", "google.generativeai", "openai", "assemblyai", "anthropic"}
    http_clients = {"httpx", "requests", "aiohttp", "urllib.request", "http.client"}
    publishers = {"upload/youtube.py", "upload/instagram.py", "upload/tiktok.py"}
    vendor_hosts = (
        "api.deepseek.com",
        "openrouter.ai",
        "api.assemblyai.com",
        "api.cloudflare.com",
        "generativelanguage.googleapis.com",
    )
    for folder in ("workshop", "upload"):
        modules = sorted((repo_root / folder).rglob("*.py"))
        assert modules
        for path in modules:
            rel = path.relative_to(repo_root).as_posix()
            banned = ai_sdks if rel in publishers else (ai_sdks | http_clients)
            leaked = banned & _imported(path)
            assert not leaked, f"{rel} imports {sorted(leaked)}"
            source = path.read_text(encoding="utf-8")
            leaked_hosts = [host for host in vendor_hosts if host in source]
            assert not leaked_hosts, f"{rel} names {leaked_hosts}"
    gateway = _imported(repo_root / "aigateway" / "routes.py") | _imported(repo_root / "aigateway" / "gemini.py")
    assert "httpx" in gateway
    assert "google.genai" in gateway


def _imported(path: Path) -> set[str]:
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
