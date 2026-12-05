"""The switchboard. One route name in, one vendor call out."""

from dataclasses import dataclass

import httpx

from config.credentials import (
    ChatCredentials,
    FramingCredentials,
    ScriptCredentials,
    SemanticCredentials,
    VisionCredentials,
)

VendorCredentials = (
    ScriptCredentials
    | SemanticCredentials
    | ChatCredentials
    | VisionCredentials
    | FramingCredentials
)


class GatewayError(Exception):
    """The vendor call did not return a decodable reply."""

    def __init__(self, detail: str, *, status: int | None = None) -> None:
        super().__init__(detail)
        self.status = status


@dataclass(frozen=True)
class GatewayReply:
    """Vendor-shaped reply. Not a signal and not a transcript."""

    status: int
    text: str = ""
    content: bytes = b""
    body: dict[str, object] | None = None
    usage: dict[str, object] | None = None
    finish_reason: str = ""


def exchange(
    route: str,
    model: str,
    payload: dict[str, object],
    creds: VendorCredentials,
) -> GatewayReply:
    """One vendor call. The route names the desk. The payload is the provider's letter."""
    if route == "workers_ai":
        from aigateway.workers_ai import workers_ai

        return workers_ai(model, payload, creds)
    if route == "assemblyai_upload":
        from aigateway.assemblyai import assemblyai_upload

        return assemblyai_upload(payload, creds)
    if route == "assemblyai_transcript":
        from aigateway.assemblyai import assemblyai_transcript

        return assemblyai_transcript(model, payload, creds)
    if route == "assemblyai_poll":
        from aigateway.assemblyai import assemblyai_poll

        return assemblyai_poll(payload, creds)
    if route == "deepseek_chat":
        from aigateway.deepseek import deepseek_chat

        return deepseek_chat(payload, creds)
    if route == "deepseek_asr":
        from aigateway.deepseek import deepseek_asr

        return deepseek_asr(payload, creds)
    if route == "openrouter":
        from aigateway.openrouter import openrouter

        return openrouter(payload, creds)
    if route == "gemini_generate":
        from aigateway.gemini import gemini_generate

        return gemini_generate(model, payload, creds)
    if route == "gemini_batch":
        from aigateway.gemini import gemini_batch

        return gemini_batch(model, payload, creds)
    raise GatewayError(f"unknown route: {route}")


def _send(
    method: str,
    url: str,
    *,
    headers: dict[str, str],
    timeout: float,
    json_body: dict[str, object] | None = None,
    content: bytes | None = None,
    files: dict[str, tuple[str, bytes, str]] | None = None,
    secrets: tuple[str, ...] = (),
) -> GatewayReply:
    try:
        response = httpx.request(
            method,
            url,
            headers=headers,
            json=json_body,
            content=content,
            files=files,
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        detail = _redact(str(exc).strip() or exc.__class__.__name__, secrets)
        raise GatewayError(detail) from exc
    parsed: object
    try:
        parsed = response.json()
    except Exception:
        parsed = None
    if response.status_code != 200:
        detail = _redact(_http_failure(response.status_code, parsed), secrets)
        raise GatewayError(detail, status=response.status_code)
    if not isinstance(parsed, dict):
        raise GatewayError("did not return JSON")
    raw_bytes = getattr(response, "content", b"")
    body_bytes = raw_bytes if isinstance(raw_bytes, bytes) else b""
    return GatewayReply(
        status=response.status_code,
        content=body_bytes,
        body=parsed,
        usage=_usage_field(parsed),
    )


def _redact(text: str, secrets: tuple[str, ...]) -> str:
    redacted = text
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, "[REDACTED]")
    return redacted


def _http_failure(status: int, body: object) -> str:
    detail = ""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            detail = str(err.get("message") or "")
        elif isinstance(err, str):
            detail = err
        errors = body.get("errors")
        if not detail and isinstance(errors, list) and errors and isinstance(errors[0], dict):
            detail = str(errors[0].get("message") or "")
    detail = " ".join(detail.split())
    if len(detail) > 300:
        detail = detail[:300]
    if detail:
        return f"request failed: {status} {detail}"
    return f"request failed: {status}"


def _message_text(body: dict[str, object] | None) -> str:
    choices = body.get("choices") if isinstance(body, dict) else None
    message = choices[0].get("message") if isinstance(choices, list) and choices else None
    content = message.get("content") if isinstance(message, dict) else None
    return content if isinstance(content, str) else ""


def _usage_field(body: dict[str, object] | None) -> dict[str, object] | None:
    if not isinstance(body, dict):
        return None
    usage = body.get("usage")
    return dict(usage) if isinstance(usage, dict) else None


def _require_key(value: str | None, vendor: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise GatewayError(f"missing {vendor} credential")
    return cleaned


