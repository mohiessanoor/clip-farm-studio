"""Composition root for one cadence tick.

``python -m cadence once --platform {youtube,instagram,tiktok}
    --base-url <url> --media-root <path> --daily-cap <n>
    [--posted-today <n>]``

Scans MEDIA_ROOT, reads upload rows from the till, picks one eligible clip,
then POSTs the existing upload door. --posted-today is optional; when omitted
the tick counts uploaded+uploading rows for that platform.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

from cadence.pick import pick_next
from cadence.request import CadenceRequestError, fetch_job_uploads, post_upload, posted_count
from cadence.scan import scan_candidates
from domain.upload import Platform, Upload

USAGE = (
    "usage: python -m cadence once --platform {youtube,instagram,tiktok} "
    "--base-url <url> --media-root <path> --daily-cap <n> [--posted-today <n>]"
)

_REQUIRED_FLAGS = (
    "--platform",
    "--base-url",
    "--media-root",
    "--daily-cap",
)
_OPTIONAL_FLAGS = ("--posted-today",)
_FLAGS = _REQUIRED_FLAGS + _OPTIONAL_FLAGS


@dataclass(frozen=True)
class _Args:
    platform: Platform
    base_url: str
    media_root: Path
    posted_today: int | None
    daily_cap: int


def main(argv: list[str] | None = None) -> int:
    args = list(argv) if argv is not None else []
    parsed = _parse_argv(args)
    if parsed is None:
        print(USAGE, file=sys.stderr)
        return 2
    candidates = scan_candidates(parsed.media_root)
    try:
        with httpx.Client() as client:
            uploads = _uploads_for(candidates, base_url=parsed.base_url, client=client)
            posted_today = (
                parsed.posted_today
                if parsed.posted_today is not None
                else posted_count(uploads, parsed.platform)
            )
            chosen = pick_next(
                candidates,
                uploads,
                platform=parsed.platform,
                media_root=parsed.media_root,
                posted_today=posted_today,
                daily_cap=parsed.daily_cap,
            )
            if chosen is None:
                return 0
            post_upload(chosen, base_url=parsed.base_url, client=client)
    except CadenceRequestError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


def _uploads_for(
    candidates: list,
    *,
    base_url: str,
    client: httpx.Client,
) -> list[Upload]:
    uploads: list[Upload] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate.job_id in seen:
            continue
        seen.add(candidate.job_id)
        uploads.extend(fetch_job_uploads(candidate.job_id, base_url=base_url, client=client))
    return uploads


def _parse_argv(args: list[str]) -> _Args | None:
    if not args or args[0] != "once":
        return None
    values: dict[str, str] = {}
    index = 1
    while index < len(args):
        flag = args[index]
        if flag not in _FLAGS or flag in values or index + 1 >= len(args):
            return None
        values[flag] = args[index + 1]
        index += 2
    if not set(_REQUIRED_FLAGS) <= set(values):
        return None
    extra = set(values) - set(_FLAGS)
    if extra:
        return None
    try:
        platform = Platform(values["--platform"])
        daily_cap = int(values["--daily-cap"])
        posted_today: int | None
        if "--posted-today" in values:
            posted_today = int(values["--posted-today"])
        else:
            posted_today = None
    except ValueError:
        return None
    if daily_cap <= 0:
        return None
    if posted_today is not None and posted_today < 0:
        return None
    base_url = values["--base-url"].strip()
    media_root = values["--media-root"].strip()
    if not base_url or not media_root:
        return None
    return _Args(
        platform=platform,
        base_url=base_url,
        media_root=Path(media_root),
        posted_today=posted_today,
        daily_cap=daily_cap,
    )


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
