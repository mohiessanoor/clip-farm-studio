"""Export YouTube cookies into ``.upload-config/youtube-cookies.txt``.

Chrome on Windows uses app-bound cookie encryption, so
``yt-dlp --cookies-from-browser chrome`` fails (DPAPI). Remote-debugging the
*default* profile also often refuses to keep port 9222 open.

Practical export (operator):
1. Sign in to YouTube in Chrome.
2. Install "Get cookies.txt LOCALLY" (or equivalent).
3. On youtube.com, export a Netscape jar.
4. Save it as ``.upload-config/youtube-cookies.txt`` (gitignored).

The cook reads that jar via ``workshop.ytdlp.for_youtube`` /
``YOUTUBE_COOKIES_FILE`` (cookies plus a JS runtime for player challenges).
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_JAR = _ROOT / ".upload-config" / "youtube-cookies.txt"


def main() -> int:
    print(
        "Chrome cookies cannot be pulled automatically on this Windows build "
        "(app-bound encryption / no stable CDP on the default profile).\n"
        f"Export a Netscape cookie jar from a logged-in youtube.com tab and save it to:\n"
        f"  {_JAR}\n"
        "Then re-run the cook. Sample and acquire already pass --cookies when that file exists.",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
