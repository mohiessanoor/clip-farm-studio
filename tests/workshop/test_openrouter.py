"""OpenRouter posts one chat completion per JSONL line."""

import json

import pytest

from aigateway import GatewayError, GatewayReply
from config.credentials import VisionCredentials
from workshop.openrouter import run_jsonl_lines


def test_openrouter_posts_each_jsonl_line(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    def fake_exchange(
        route: str,
        model: str,
        payload: dict[str, object],
        creds: object,
    ) -> GatewayReply:
        seen["route"] = route
        seen["model"] = model
        seen["payload"] = payload
        seen["creds"] = creds
        return GatewayReply(
            status=200,
            text='{"text": "goal"}',
            body={"choices": [{"message": {"content": '{"text": "goal"}'}}]},
        )

    monkeypatch.setattr("workshop.openrouter.exchange", fake_exchange)
    body = {
        "model": "qwen/qwen3-vl-8b-instruct",
        "messages": [{"role": "user", "content": "Name this frame."}],
    }
    jsonl = json.dumps({"custom_id": "frame-0", "body": body})
    creds = VisionCredentials(openrouter_api_key="or-test")
    raw = run_jsonl_lines(jsonl, "qwen/qwen3-vl-8b-instruct", creds)
    assert seen["route"] == "openrouter"
    assert seen["model"] == "qwen/qwen3-vl-8b-instruct"
    assert seen["payload"] == body
    assert seen["creds"] is creds
    row = json.loads(raw)
    assert row["custom_id"] == "frame-0"
    assert row["response"]["body"]["choices"][0]["message"]["content"] == '{"text": "goal"}'


def test_a_failed_line_does_not_drop_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    outcomes: list[object] = [
        GatewayError("request failed: 429", status=429),
        GatewayReply(
            status=200,
            text='{"text": "goal"}',
            body={"choices": [{"message": {"content": '{"text": "goal"}'}}]},
        ),
    ]

    def fake_exchange(*_args: object, **_kwargs: object) -> GatewayReply:
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, GatewayReply)
        return outcome

    monkeypatch.setattr("workshop.openrouter.exchange", fake_exchange)
    jsonl = "\n".join(
        [
            json.dumps({"custom_id": "frame-0", "body": {"model": "qwen/qwen3-vl-8b-instruct"}}),
            json.dumps({"custom_id": "frame-1", "body": {"model": "qwen/qwen3-vl-8b-instruct"}}),
        ]
    )
    raw = run_jsonl_lines(
        jsonl,
        "qwen/qwen3-vl-8b-instruct",
        VisionCredentials(openrouter_api_key="or-test"),
    )
    rows = [json.loads(line) for line in raw.splitlines()]
    assert rows[0]["custom_id"] == "frame-0"
    assert rows[0]["response"]["body"]["choices"][0]["message"]["content"] == ""
    assert rows[1]["custom_id"] == "frame-1"
    assert '"goal"' in rows[1]["response"]["body"]["choices"][0]["message"]["content"]


def test_a_missing_openrouter_key_is_refused() -> None:
    with pytest.raises(ValueError, match="VisionCredentials requires openrouter_api_key"):
        VisionCredentials(openrouter_api_key="")
