"""Cook tray keeps which ear won, which failed, calls, 429s, and cost estimates."""

import json
from pathlib import Path

import pytest

from aigateway import GatewayError, GatewayReply
from config.credentials import ScriptCredentials
from workshop.script import script_from_clips


def test_script_telemetry_names_winner_failures_and_429s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clip = tmp_path / "listen" / "clip_000.flac"
    clip.parent.mkdir()
    clip.write_bytes(b"flac")
    tray = tmp_path / "tray"
    calls = {"n": 0}

    def fake_exchange(route: str, model: str, payload: object, creds: object) -> GatewayReply:
        calls["n"] += 1
        if route == "workers_ai":
            raise GatewayError("request failed: 429 quota", status=429)
        if route == "assemblyai_upload":
            return GatewayReply(status=200, body={"upload_url": "https://example/a"})
        if route == "assemblyai_transcript":
            return GatewayReply(status=200, body={"id": "tx-1"})
        if route == "assemblyai_poll":
            return GatewayReply(status=200, body={"status": "completed", "text": "spoken words"})
        raise AssertionError(route)

    monkeypatch.setattr("workshop.script.exchange", fake_exchange)
    monkeypatch.setattr("workshop.script._audio_seconds", lambda _path: 120.0)
    monkeypatch.setattr("workshop.script.time.sleep", lambda _seconds: None)

    creds = ScriptCredentials(
        workers_ai_token="wk",
        cloudflare_account_id="acct",
        assemblyai_api_key="asm",
    )
    script = script_from_clips([clip], tray, creds)
    assert script.text == "spoken words"

    payload = json.loads((tray / "script_telemetry.json").read_text(encoding="utf-8"))
    assert payload["kind"] == "script_telemetry"
    assert payload["tiles"][0]["winner"] == "assemblyai universal-2"
    assert payload["tiles"][0]["model"] == "universal-2"
    roles = [(row["ear"], row["role"], row["rate_limited_calls"]) for row in payload["attempts"]]
    assert roles[0][0].startswith("workers-ai")
    assert roles[0][1] == "failure"
    assert roles[0][2] >= 1
    assert roles[-1] == ("assemblyai universal-2", "success", 0)
    assert payload["summary"]["rate_limited_calls"] >= 1
    assert payload["summary"]["success_ears"] == {"assemblyai universal-2": 1}
    assert "workers-ai whisper-large-v3-turbo" in payload["summary"]["failure_ears"]
    assert payload["summary"]["api_calls"] == calls["n"]
    assert (tray / "fallback.txt").is_file()
