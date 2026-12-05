"""AssemblyAI routes."""

from aigateway.routes import GatewayError, GatewayReply, VendorCredentials, _message_text, _require_key, _send, _usage_field


from config.credentials import ScriptCredentials

_ASSEMBLYAI = "https://api.assemblyai.com/v2"


def assemblyai_upload(payload: dict[str, object], creds: VendorCredentials) -> GatewayReply:
    key = _assemblyai_key("assemblyai_upload", creds)
    content = payload.get("content")
    if not isinstance(content, bytes):
        raise GatewayError("assemblyai upload is missing")
    return _send(
        "POST",
        f"{_ASSEMBLYAI}/upload",
        headers={"authorization": key},
        content=content,
        timeout=600.0,
        secrets=(key,),
    )


def assemblyai_transcript(
    model: str, payload: dict[str, object], creds: VendorCredentials
) -> GatewayReply:
    key = _assemblyai_key("assemblyai_transcript", creds)
    audio_url = payload.get("audio_url")
    if not isinstance(audio_url, str) or not audio_url.strip():
        raise GatewayError("assemblyai audio url is missing")
    return _send(
        "POST",
        f"{_ASSEMBLYAI}/transcript",
        headers={"authorization": key},
        json_body={"audio_url": audio_url, "speech_models": [model]},
        timeout=60.0,
        secrets=(key,),
    )


def assemblyai_poll(payload: dict[str, object], creds: VendorCredentials) -> GatewayReply:
    key = _assemblyai_key("assemblyai_poll", creds)
    transcript_id = payload.get("transcript_id")
    if not isinstance(transcript_id, str) or not transcript_id:
        raise GatewayError("assemblyai transcript id is missing")
    return _send(
        "GET",
        f"{_ASSEMBLYAI}/transcript/{transcript_id}",
        headers={"authorization": key},
        timeout=60.0,
        secrets=(key,),
    )


def _assemblyai_key(route: str, creds: VendorCredentials) -> str:
    if not isinstance(creds, ScriptCredentials):
        raise TypeError(f"{route} requires ScriptCredentials, got {type(creds).__name__}")
    return _require_key(creds.assemblyai_api_key, "assemblyai")


