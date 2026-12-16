"""Composition root for ``python -m operator_mcp``. Reads DATABASE_URL once; serve does not."""

from __future__ import annotations

import os

from operator_mcp.server import serve


def main() -> None:
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not set")
    serve(database_url=url)


if __name__ == "__main__":
    main()
