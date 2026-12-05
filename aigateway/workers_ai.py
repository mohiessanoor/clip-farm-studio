"""Workers AI route."""

from aigateway.routes import GatewayError, GatewayReply, VendorCredentials, _message_text, _require_key, _send, _usage_field


from config.credentials import ScriptCredentials

_WORKERS_AI = (
    "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
)


def workers_ai(
    model: str, payload: dict[str, object], creds: VendorCredentials
) -> GatewayReply:
    if not isinstance(creds, ScriptCredentials):
        raise TypeError(f"workers_ai requires ScriptCredentials, got {type(creds).__name__}")
    account = _require_key(creds.cloudflare_account_id, "cloudflare account")
    token = _require_key(creds.workers_ai_token, "workers_ai")
    url = _WORKERS_AI.format(account_id=account, model=model)
    reply = _send(
        "POST",
        url,
        headers={"Authorization": f"Bearer {token}"},
        json_body=payload,
        timeout=600.0,
        secrets=(token, account),
    )
    spoken = ""
    if isinstance(reply.body, dict):
        result = reply.body.get("result")
        words = result.get("text") if isinstance(result, dict) else None
        if isinstance(words, str):
            spoken = words
    return GatewayReply(
        status=reply.status,
        text=spoken,
        content=reply.content,
        body=reply.body,
        usage=reply.usage,
    )
