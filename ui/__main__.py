"""Open the desktop frame. The till must already be listening on this port."""

from __future__ import annotations

import argparse

from ui.window import start_desktop_window


def main() -> None:
    parser = argparse.ArgumentParser(description="Clip Farm Studio window")
    parser.add_argument("--port", default=8000)
    parser.add_argument("--title", default="Clip Farm Studio")
    args = parser.parse_args()
    start_desktop_window(port=int(args.port), title=args.title)


if __name__ == "__main__":
    main()
