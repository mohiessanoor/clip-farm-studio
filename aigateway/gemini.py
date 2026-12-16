"""Gemini generate and batch routes."""

import time
from typing import Any

from google import genai
from google.genai import types

from aigateway.routes import GatewayError, GatewayReply, VendorCredentials, _redact, _require_key
from config.credentials import ChatCredentials, FramingCredentials, ScriptCredentials, SemanticCredentials

_GENERATE_TIMEOUT_MS = 10 * 60 * 1000
_BATCH_TIMEOUT_SECONDS = 3600.0
_DONE = {
    "JOB_STATE_SUCCEEDED",
    "JOB_STATE_FAILED",
    "JOB_STATE_CANCELLED",
    "JOB_STATE_EXPIRED",
}
_POLL_SECONDS = 1.0


def gemini_generate(
    model: str, payload: dict[str, object], creds: VendorCredentials
) -> GatewayReply:
    if not isinstance(creds, (ScriptCredentials, FramingCredentials)):
        raise TypeError(
            f"gemini_generate requires ScriptCredentials or FramingCredentials, got {type(creds).__name__}"
        )
    api_key = _require_key(creds.gemini_api_key, "gemini")
    path = payload.get("path")
    mime_type = payload.get("mime_type")
    instruction = payload.get("system_instruction")
    response_mime = payload.get("response_mime_type")
    if not isinstance(path, str) or not isinstance(mime_type, str):
        raise GatewayError("gemini file is missing")
    if not isinstance(instruction, str) or not isinstance(response_mime, str):
        raise GatewayError("gemini request is missing")
    client = _gemini_client(api_key)
    uploaded: Any = None
    try:
        uploaded = client.files.upload(
            file=path,
            config=types.UploadFileConfig(mime_type=mime_type),
        )
        max_tokens = payload.get("max_output_tokens")
        if isinstance(max_tokens, int):
            config = types.GenerateContentConfig(
                system_instruction=instruction,
                response_mime_type=response_mime,
                max_output_tokens=max_tokens,
            )
        else:
            config = types.GenerateContentConfig(
                system_instruction=instruction,
                response_mime_type=response_mime,
            )
        response = client.models.generate_content(
            model=model,
            contents=[uploaded],
            config=config,
        )
    except GatewayError:
        raise
    except Exception as exc:
        detail = _redact(str(exc).strip() or exc.__class__.__name__, (api_key,))
        raise GatewayError(detail) from exc
    finally:
        name = getattr(uploaded, "name", None) if uploaded is not None else None
        if isinstance(name, str) and name:
            try:
                client.files.delete(name=name)
            except Exception:
                pass
    raw = str(getattr(response, "text", None) or "").strip()
    return GatewayReply(
        status=200,
        text=raw,
        finish_reason=_finish_reason(response),
        usage=_usage_metadata(response),
    )


def gemini_batch(model: str, request: dict[str, object], creds: VendorCredentials) -> GatewayReply:
    """Submit one inline batch, wait, and return the reply text.

    A key without batch access refuses the create call before it reads the request.
    The same model is then asked once, with the same instruction and the same body.
    """
    api_key = _gemini_batch_key(creds)
    client = _gemini_client(api_key)
    src: Any = [request]
    try:
        job = client.batches.create(model=model, src=src)
    except GatewayError:
        raise
    except Exception as exc:
        if _batch_closed(exc):
            return _gemini_once(client, model, request, api_key)
        detail = _redact(str(exc).strip() or exc.__class__.__name__, (api_key,))
        raise GatewayError(f"{model} failed: {detail}") from exc
    deadline = time.monotonic() + _BATCH_TIMEOUT_SECONDS
    while getattr(getattr(job, "state", None), "name", "") not in _DONE:
        if time.monotonic() >= deadline:
            raise GatewayError(f"{model} failed: batch timed out")
        time.sleep(_POLL_SECONDS)
        name = job.name
        if not isinstance(name, str) or not name:
            raise GatewayError(f"{model} failed: batch has no name")
        job = client.batches.get(name=name)
    state = getattr(getattr(job, "state", None), "name", "")
    if state != "JOB_STATE_SUCCEEDED":
        raise GatewayError(f"{model} failed: batch {state or 'unknown'}")
    dest = getattr(job, "dest", None)
    replies = getattr(dest, "inlined_responses", None) or ()
    if not replies:
        raise GatewayError(f"{model} failed: batch returned no replies")
    inline = replies[0]
    error = getattr(inline, "error", None)
    if error:
        raise GatewayError(f"{model} failed: {_redact(str(error), (api_key,))}")
    response = getattr(inline, "response", None)
    raw = str(getattr(response, "text", None) or "").strip()
    if not raw:
        raise GatewayError(f"{model} failed: returned no text")
    return GatewayReply(
        status=200,
        text=raw,
        finish_reason=_finish_reason(response),
        usage=_usage_metadata(response),
    )


def _batch_closed(exc: Exception) -> bool:
    return "failed_precondition" in str(exc).lower()


def _gemini_once(client: Any, model: str, request: dict[str, object], api_key: str) -> GatewayReply:
    contents = request.get("contents")
    if contents is None:
        raise GatewayError("gemini request is missing")
    config_raw = request.get("config")
    config = None
    if isinstance(config_raw, dict):
        kwargs: dict[str, object] = {}
        instruction = config_raw.get("system_instruction")
        response_mime = config_raw.get("response_mime_type")
        if isinstance(instruction, str):
            kwargs["system_instruction"] = instruction
        if isinstance(response_mime, str):
            kwargs["response_mime_type"] = response_mime
        if kwargs:
            config = types.GenerateContentConfig(**kwargs)
    try:
        response = client.models.generate_content(model=model, contents=contents, config=config)
    except GatewayError:
        raise
    except Exception as exc:
        detail = _redact(str(exc).strip() or exc.__class__.__name__, (api_key,))
        raise GatewayError(f"{model} failed: {detail}") from exc
    raw = str(getattr(response, "text", None) or "").strip()
    if not raw:
        raise GatewayError(f"{model} failed: returned no text")
    return GatewayReply(
        status=200,
        text=raw,
        finish_reason=_finish_reason(response),
        usage=_usage_metadata(response),
    )


def _gemini_client(api_key: str) -> genai.Client:
    cleaned = api_key.strip()
    if not cleaned:
        raise GatewayError("missing gemini credential")
    # JSON response mode is served on v1beta. v1 rejects response_mime_type.
    return genai.Client(
        api_key=cleaned,
        http_options=types.HttpOptions(
            api_version="v1beta",
            timeout=_GENERATE_TIMEOUT_MS,
        ),
    )


def _usage_metadata(response: object) -> dict[str, object] | None:
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return None
    usage: dict[str, object] = {}
    for name in ("prompt_token_count", "candidates_token_count", "total_token_count"):
        value = getattr(meta, name, None)
        if isinstance(value, int):
            usage[name] = value
    return usage or None


def _finish_reason(response: object) -> str:
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return ""
    finish = getattr(candidates[0], "finish_reason", None)
    named = getattr(finish, "name", None)
    return str(named or finish or "")


def _gemini_batch_key(creds: VendorCredentials) -> str:
    if not isinstance(creds, (SemanticCredentials, ChatCredentials)):
        raise TypeError(
            f"gemini_batch requires SemanticCredentials or ChatCredentials, got {type(creds).__name__}"
        )
    return _require_key(creds.gemini_api_key, "gemini")


