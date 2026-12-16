"""Stage 6 desktop window config tests (offline, no pywebview display required).

Locks SPEC door 6: pywebview window targets http://127.0.0.1 only.
"""

from __future__ import annotations

import pytest


def _load_window_api():
    from ui import window

    return window


def test_window_host_constant_is_loopback_ipv4_only() -> None:
    window = _load_window_api()
    assert window.WINDOW_HOST == "127.0.0.1"


def test_window_url_and_config_target_127_0_0_1() -> None:
    window = _load_window_api()
    url = window.window_url(8123)
    assert url == "http://127.0.0.1:8123"

    cfg = window.build_window_config(port=8123, title="Clip Farm Studio")
    assert cfg.url == "http://127.0.0.1:8123"
    assert cfg.title == "Clip Farm Studio"


@pytest.mark.parametrize(
    "valid_url",
    [
        "http://127.0.0.1",
        "http://127.0.0.1/",
        "http://127.0.0.1:8000",
        "http://127.0.0.1:8000/",
    ],
)
def test_validate_window_url_accepts_http_127_0_0_1(valid_url: str) -> None:
    window = _load_window_api()
    assert window.validate_window_url(valid_url) == valid_url


@pytest.mark.parametrize(
    "forbidden_url",
    [
        "",
        "http://0.0.0.0:8000",
        "http://localhost:8000",
        "http://racknerd.local:8000",
        "https://example.com",
        "http://192.168.1.10:8000",
        "https://127.0.0.1:8000",
        "file:///C:/index.html",
        "http://127.0.0.1.evil.com:8000",
    ],
)
def test_validate_window_url_rejects_non_127_0_0_1_or_non_http_targets(
    forbidden_url: str,
) -> None:
    window = _load_window_api()
    with pytest.raises(ValueError):
        window.validate_window_url(forbidden_url)


@pytest.mark.parametrize(
    "bad_port",
    [99999, 65536, 0, -1, "notaport", "", "   ", "80.5", None, True, 1.5],
)
def test_window_url_rejects_invalid_ports(bad_port: object) -> None:
    window = _load_window_api()
    with pytest.raises(ValueError):
        window.window_url(bad_port)  # type: ignore[arg-type]


def test_start_desktop_window_opens_loopback_http() -> None:
    window = _load_window_api()
    opened: list[tuple[str, str, dict[str, object]]] = []
    started: list[bool] = []

    def create_window(title: str, url: str, **kwargs: object) -> None:
        opened.append((title, url, kwargs))

    def start() -> None:
        started.append(True)

    config = window.start_desktop_window(
        port=8000,
        title="Clip Farm Studio",
        create_window=create_window,
        start=start,
    )
    assert config.url == "http://127.0.0.1:8000"
    assert opened == [
        ("Clip Farm Studio", "http://127.0.0.1:8000", {"text_select": True})
    ]
    assert started == [True]


def test_start_desktop_window_names_soft_require_when_pywebview_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    window = _load_window_api()
    real_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "webview" or name.startswith("webview."):
            raise ImportError("No module named 'webview'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ImportError, match="requirements-desktop"):
        window.start_desktop_window(port=8000, title="Clip Farm Studio")
