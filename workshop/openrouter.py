"""OpenRouter provider. Qwen naming through OpenRouter. Vision still hands JSONL; the gateway posts each line."""

import json

from aigateway import GatewayError, exchange
from config.credentials import VisionCredentials


class OpenRouterError(Exception):
    """The OpenRouter naming call did not return JSONL."""

#jsonl because you can process one line at a time. good for batchapis
def run_jsonl_lines(jsonl: str, model: str, creds: VisionCredentials) -> str:
    """Post each JSONL body through the gateway. A failed line is an empty reply."""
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
        rows.append(json.dumps({"custom_id": custom_id, "response": {"body": _reply(model, payload, creds)}}))
    return "\n".join(rows)


def _reply(model: str, payload: dict[str, object], creds: VisionCredentials) -> dict[str, object]:
    """One failed POST stays on this line. The gateway does not decide that."""
    empty: dict[str, object] = {"choices": [{"message": {"content": ""}}]}
    try:
        reply = exchange("openrouter", model, payload, creds)
    except GatewayError:
        return empty
    return reply.body if isinstance(reply.body, dict) else empty
