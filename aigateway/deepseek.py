"""DeepSeek chat and speech routes."""

from aigateway.routes import GatewayError, GatewayReply, VendorCredentials, _message_text, _require_key, _send, _usage_field


from config.credentials import ChatCredentials, ScriptCredentials, SemanticCredentials

_DEEPSEEK_CHAT = "https://api.deepseek.com/v1/chat/completions"
_DEEPSEEK_ASR = "https://api.deepseek.com/v1/tools/asr"


def deepseek_chat(payload: dict[str, object], creds: VendorCredentials) -> GatewayReply:
    if not isinstance(creds, (SemanticCredentials, ChatCredentials)):
        raise TypeError(
            f"deepseek_chat requires SemanticCredentials or ChatCredentials, got {type(creds).__name__}"
        )
    key = _require_key(creds.deepseek_api_key, "deepseek")
    reply = _send(
        "POST",
        _DEEPSEEK_CHAT,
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


def deepseek_asr(payload: dict[str, object], creds: VendorCredentials) -> GatewayReply:
    if not isinstance(creds, ScriptCredentials):
        raise TypeError(f"deepseek_asr requires ScriptCredentials, got {type(creds).__name__}")
    key = _require_key(creds.deepseek_api_key, "deepseek")
    filename = payload.get("filename")
    audio = payload.get("audio")
    content_type = payload.get("content_type")
    if not isinstance(filename, str) or not isinstance(audio, bytes):
        raise GatewayError("deepseek audio is missing")
    if not isinstance(content_type, str):
        content_type = "audio/wav"
    reply = _send(
        "POST",
        _DEEPSEEK_ASR,
        headers={"Authorization": f"Bearer {key}"},
        files={"file": (filename, audio, content_type)},
        timeout=600.0,
        secrets=(key,),
    )
    spoken = reply.body.get("text") if isinstance(reply.body, dict) else None
    text = spoken if isinstance(spoken, str) else ""
    return GatewayReply(
        status=reply.status,
        text=text,
        content=reply.content,
        body=reply.body,
        usage=reply.usage,
    )


