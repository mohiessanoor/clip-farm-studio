"""OpenRouter route."""

from aigateway.routes import GatewayError, GatewayReply, VendorCredentials, _message_text, _require_key, _send, _usage_field


from config.credentials import VisionCredentials

_OPENROUTER = "https://openrouter.ai/api/v1/chat/completions"


def openrouter(payload: dict[str, object], creds: VendorCredentials) -> GatewayReply:
    if not isinstance(creds, VisionCredentials):
        raise TypeError(f"openrouter requires VisionCredentials, got {type(creds).__name__}")
    key = _require_key(creds.openrouter_api_key, "openrouter")
    reply = _send(
        "POST",
        _OPENROUTER,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json_body=payload,
        timeout=120.0,
        secrets=(key,),
    )
    return GatewayReply(
        status=reply.status,
        text=_message_text(reply.body),
        content=reply.content,
        body=reply.body,
        usage=_usage_field(reply.body),
    )

