"""Composition root: ``python -m handoff once``.

Runs the laptop Stage 6 chain (library, listings, sync). No upload, no cadence.
"""

from __future__ import annotations

import logging
import sys

from config import env as envfile
from handoff.run import run_once


def main(argv: list[str] | None = None) -> int:
    envfile.load_env()
    args = list(argv) if argv is not None else []
    if args != ["once"]:
        print("usage: python -m handoff once", file=sys.stderr)
        return 2
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        result = run_once()
    except Exception as exc:
        print(f"handoff failed: {exc}", file=sys.stderr)
        return 1
    print(f"placed {result.placed}, listed {result.listed}, synced {result.synced}")
    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
