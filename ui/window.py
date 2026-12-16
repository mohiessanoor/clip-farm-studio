"""pywebview window config: loopback HTTP only."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

WINDOW_HOST = "127.0.0.1"


@dataclass(frozen=True)
class WindowConfig:
    url: str
    title: str


def validate_port(port: int | str) -> int:
    """Return port as int, or raise ValueError unless it is in 1-65535."""
    if isinstance(port, bool):
        raise ValueError("port must be an integer")
    if isinstance(port, str):
        text = port.strip()
        if not text.isascii() or not text.isdigit():
            raise ValueError(f"port must be an integer, got {port!r}")
        value = int(text)
    elif isinstance(port, int):
        value = port
    else:
        raise ValueError(f"port must be an integer, got {port!r}")
    if not 1 <= value <= 65535:
        raise ValueError(f"port must be between 1 and 65535, got {value}")
    return value


def window_url(port: int | str) -> str:
    return f"http://{WINDOW_HOST}:{validate_port(port)}"


def validate_window_url(url: str) -> str:
    if not isinstance(url, str) or not url:
        raise ValueError("window url is required")
    parts = urlsplit(url)
    if parts.scheme != "http":
        raise ValueError("window url must use http")
    if parts.hostname != WINDOW_HOST:
        raise ValueError("window url host must be loopback ipv4")
    if parts.path not in {"", "/"}:
        raise ValueError("window url path must be empty or /")
    if parts.query or parts.fragment or parts.username or parts.password:
        raise ValueError("window url must not carry credentials, query, or fragment")
    return url


def build_window_config(*, port: int, title: str) -> WindowConfig:
    url = validate_window_url(window_url(port))
    return WindowConfig(url=url, title=title)


def start_desktop_window(
    *,
    port: int,
    title: str,
    create_window: object | None = None,
    start: object | None = None,
) -> WindowConfig:
    """Open the frame onto the till. Does not start uvicorn and does not cook.

    ``pywebview`` is a soft requirement: the till HTMX page and OpenClaw work
    without it. Install from ``requirements-desktop.txt`` for ``python -m ui``.
    """
    config = build_window_config(port=port, title=title)
    if create_window is None or start is None:
        try:
            import webview
        except ImportError as exc:
            raise ImportError(
                "pywebview is not installed. The till search bar still works at "
                f"{config.url} in a browser. For the desktop frame: "
                "pip install -r requirements-desktop.txt"
            ) from exc

        opener = webview.create_window if create_window is None else create_window
        runner = webview.start if start is None else start
    else:
        opener = create_window
        runner = start
    opener(config.title, config.url, text_select=True)
    runner()
    return config
