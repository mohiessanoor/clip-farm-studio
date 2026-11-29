"""OpenRouter posts one chat completion per JSONL line."""

import json

import pytest

from workshop.openrouter import OpenRouterError, run_jsonl_lines


def test_openrouter_posts_each_jsonl_line(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, object] = {}

    class _Reply:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"choices": [{"message": {"content": '{"text": "goal"}'}}]}

    def fake_post(url: str, **kwargs: object) -> _Reply:
        seen["url"] = url
        seen["headers"] = kwargs["headers"]
        seen["json"] = kwargs["json"]
        return _Reply()

    monkeypatch.setenv("OPENROUTER", "or-test")
    monkeypatch.setattr("workshop.openrouter.httpx.post", fake_post)
    body = {
        "model": "qwen/qwen3-vl-8b-instruct",
        "messages": [{"role": "user", "content": "Name this frame."}],
    }
    jsonl = json.dumps({"custom_id": "frame-0", "body": body})
    raw = run_jsonl_lines(jsonl, "qwen/qwen3-vl-8b-instruct")
    assert seen["url"] == "https://openrouter.ai/api/v1/chat/completions"
    headers = seen["headers"]
    assert isinstance(headers, dict)
    assert headers["Authorization"] == "Bearer or-test"
    assert seen["json"] == body
    row = json.loads(raw)
    assert row["custom_id"] == "frame-0"
    assert row["response"]["body"]["choices"][0]["message"]["content"] == '{"text": "goal"}'


def test_a_failed_line_does_not_drop_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Reply:
        def __init__(self, status_code: int, content: str) -> None:
            self.status_code = status_code
            self._content = content

        def json(self) -> dict[str, object]:
            return {"choices": [{"message": {"content": self._content}}]}

    replies = iter(
        [
            _Reply(429, ""),
            _Reply(200, '{"text": "goal"}'),
        ]
    )

    def fake_post(_url: str, **_kwargs: object) -> _Reply:
        return next(replies)

    monkeypatch.setenv("OPENROUTER", "or-test")
    monkeypatch.setattr("workshop.openrouter.httpx.post", fake_post)
    jsonl = "\n".join(
        [
            json.dumps({"custom_id": "frame-0", "body": {"model": "qwen/qwen3-vl-8b-instruct"}}),
            json.dumps({"custom_id": "frame-1", "body": {"model": "qwen/qwen3-vl-8b-instruct"}}),
        ]
    )
    raw = run_jsonl_lines(jsonl, "qwen/qwen3-vl-8b-instruct")
    rows = [json.loads(line) for line in raw.splitlines()]
    assert rows[0]["custom_id"] == "frame-0"
    assert rows[0]["response"]["body"]["choices"][0]["message"]["content"] == ""
    assert rows[1]["custom_id"] == "frame-1"
    assert '"goal"' in rows[1]["response"]["body"]["choices"][0]["message"]["content"]


def test_a_missing_openrouter_key_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENROUTER", raising=False)
    with pytest.raises(OpenRouterError, match="OPENROUTER is not set"):
        run_jsonl_lines("{}", "qwen/qwen3-vl-8b-instruct")
