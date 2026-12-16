"""Off is the default. One explicit look is not the unattended loop."""

import pytest

from discovery.__main__ import main


def test_autonomous_off_returns_without_a_credential_or_a_look(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("discovery.__main__.envfile.load_env", lambda: None)
    monkeypatch.delenv("AUTONOMOUS", raising=False)

    def refuse() -> None:
        raise AssertionError("must not load twitch credentials")

    monkeypatch.setattr("discovery.__main__.load_discovery_credentials", refuse)
    assert main() == 0


def test_an_unknown_command_does_not_load_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("discovery.__main__.envfile.load_env", lambda: None)

    def refuse() -> None:
        raise AssertionError("must not load twitch credentials")

    monkeypatch.setattr("discovery.__main__.load_discovery_credentials", refuse)
    assert main(["forever"]) == 2


def test_autonomous_true_does_not_look(monkeypatch: pytest.MonkeyPatch) -> None:
    """A flag is not a clock. Discovery looks when the batch is exhausted."""
    monkeypatch.setattr("discovery.__main__.envfile.load_env", lambda: None)
    monkeypatch.setenv("AUTONOMOUS", "true")

    def refuse() -> None:
        raise AssertionError("must not load twitch credentials")

    monkeypatch.setattr("discovery.__main__.load_discovery_credentials", refuse)
    assert main() == 0


def test_once_looks_one_time_and_does_not_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("discovery.__main__.envfile.load_env", lambda: None)
    monkeypatch.delenv("AUTONOMOUS", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://example/pipeline")
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(
        "discovery.__main__.load_discovery_credentials",
        lambda: ("twitch", "youtube", "kick"),
    )
    steps: list[str] = []

    class _Conn:
        def __enter__(self) -> "_Conn":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def ensure_schema(_conn: object) -> None:
        steps.append("schema")

    def poll_once(*_args: object, **_kwargs: object) -> tuple[object, ...]:
        steps.append("look")
        return ()

    def refuse_redis(_url: str) -> None:
        raise AssertionError("one look must not open redis when REDIS_URL is unset")

    monkeypatch.setattr("discovery.__main__.psycopg.connect", lambda *_a, **_k: _Conn())
    monkeypatch.setattr("discovery.__main__.ensure_schema", ensure_schema)
    monkeypatch.setattr("discovery.__main__.poll_once", poll_once)
    monkeypatch.setattr("discovery.__main__.Redis.from_url", refuse_redis)
    assert main(["once"]) == 0
    assert steps == ["schema", "look"]
