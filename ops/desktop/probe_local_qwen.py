"""Minimal LOCAL_QWEN live check for ops/desktop/probe-studio.ps1."""

from __future__ import annotations

import socket
import sys
from pathlib import Path
from urllib.parse import urlparse

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from config import env as envfile  # noqa: E402


def main() -> int:
    envfile.load_env()
    from local_qwen import default_client

    client = default_client()
    parsed = urlparse(client._base_url if hasattr(client, "_base_url") else "http://127.0.0.1:11434")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    host = parsed.hostname or "127.0.0.1"
    with socket.create_connection((host, port), timeout=2.0):
        pass

    out = client(
        "Reply with exactly: ok",
        enable_thinking=False,
        temperature=0.0,
        max_tokens=8,
        timeout=60.0,
    )
    ok = "ok" in (out or "").lower()
    print(f"local_qwen_live={'OK' if ok else 'FAIL'} model={client._model}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())