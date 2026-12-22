"""Local laptop Qwen client. HTTP to localhost Ollama only.

No remote vendor, no aigateway. Callers inject the returned callable.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlparse

_DEFAULT_BASE_URL = "http://127.0.0.1:11434"
_DEFAULT_MODEL = "qwen2.5:latest"
_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def default_client() -> "LocalQwenClient":
    """One read of the local endpoint settings. Composition calls this."""
    base_url = os.environ.get("LOCAL_QWEN_BASE_URL", _DEFAULT_BASE_URL)
    model = os.environ.get("LOCAL_QWEN_MODEL", _DEFAULT_MODEL).strip() or _DEFAULT_MODEL
    return LocalQwenClient(base_url=base_url, model=model)


class LocalQwenClient:
    """Callable with the listing signature: prompt plus generation bounds."""

    def __init__(self, *, base_url: str, model: str) -> None:
        self._base_url = _require_localhost(base_url)
        self._model = model

    def __call__(
        self,
        prompt: str,
        *,
        enable_thinking: bool,
        temperature: float,
        max_tokens: int,
        timeout: float,
    ) -> str:
        # Integration tests inject fakes. A live localhost call would hang CI.
        if os.environ.get("PYTEST_CURRENT_TEST"):
            raise ConnectionError("local qwen skipped under pytest")
        return _complete(
            base_url=self._base_url,
            model=self._model,
            prompt=prompt,
            enable_thinking=enable_thinking,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
        )


def _require_localhost(base_url: str) -> str:
    parsed = urlparse(base_url.strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or host not in _LOCAL_HOSTS:
        raise ConnectionError("local qwen base url must be a localhost endpoint")
    return base_url.strip().rstrip("/")


def _complete(
    *,
    base_url: str,
    model: str,
    prompt: str,
    enable_thinking: bool,
    temperature: float,
    max_tokens: int,
    timeout: float,
) -> str:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt if prompt is not None else ""}],
        "stream": False,
        "think": bool(enable_thinking),
        "options": {
            "temperature": temperature,
            "num_predict": max_tokens,
        },
    }
    payload = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, TimeoutError):
            raise TimeoutError(str(reason)) from exc
        if isinstance(reason, OSError):
            raise ConnectionError(str(reason)) from exc
        raise ConnectionError(str(exc)) from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("local qwen reply was not json") from exc
    message = data.get("message") if isinstance(data, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        return ""
    return content
