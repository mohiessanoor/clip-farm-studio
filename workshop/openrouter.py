"""Qwen naming through OpenRouter. Vision still hands JSONL; this module posts each line."""

import json
import os

import httpx

import envfile

envfile.load_env()

_OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterError(Exception):
    """The OpenRouter naming call did not return JSONL."""


def run_jsonl_lines(jsonl: str, model: str) -> str:
    """Post each JSONL body to OpenRouter. A failed line is an empty reply, not a raised job."""
    key = _env_key("OPENROUTER")
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    rows: list[str] = []
    for line in jsonl.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            raise OpenRouterError(f"{model} failed: did not return JSON") from exc
        if not isinstance(request, dict):
            raise OpenRouterError(f"{model} failed: did not return JSON")
        custom_id = request.get("custom_id")
        body = request.get("body")
        if not isinstance(custom_id, str) or not isinstance(body, dict):
            raise OpenRouterError(f"{model} failed: did not return JSON")
        payload = dict(body)
        payload.setdefault("model", model)
        reply = _reply_from_openrouter(headers, payload)
        rows.append(
            json.dumps({"custom_id": custom_id, "response": {"body": reply}})
        )
    return "\n".join(rows)


def _reply_from_openrouter(
    headers: dict[str, str], payload: dict[str, object]
) -> dict[str, object]:
    empty = {"choices": [{"message": {"content": ""}}]}
    try:
        response = httpx.post(
            _OPENROUTER,
            headers=headers,
            json=payload,
            timeout=120.0,
        )
    except httpx.HTTPError:
        return empty
    if response.status_code != 200:
        return empty
    try:
        reply = response.json()
    except Exception:
        return empty
    return reply if isinstance(reply, dict) else empty


def _env_key(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise OpenRouterError(f"{name} is not set")
    return value
