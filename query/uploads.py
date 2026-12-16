"""Upload history read model. Uses jobs.updated_at; uploads have no own clock."""

from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg

from domain.upload import Upload
from ledger.inspect import fetch_uploads_matching

Connection = psycopg.Connection[Any]


def upload_history(
    conn: Connection,
    *,
    status: str | None = None,
    hours: float | None = None,
    needle: str | None = None,
) -> tuple[dict[str, object], ...]:
    since = None
    if hours is not None:
        since = datetime.now(timezone.utc) - timedelta(hours=float(hours))
    rows = fetch_uploads_matching(conn, status=status, since=since, needle=needle)
    return tuple(_record(upload, stamp) for upload, stamp in rows)


def _record(upload: Upload, stamp: datetime | None) -> dict[str, object]:
    return {
        "job_id": upload.job_id,
        "clip_id": upload.clip_id,
        "platform": upload.platform.value,
        "status": upload.status.value,
        "error": upload.error,
        "public_url": upload.public_url,
        "job_updated_at": None if stamp is None else stamp.isoformat(),
    }
