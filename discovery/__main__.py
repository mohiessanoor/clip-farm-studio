"""One discovery process.

``python -m discovery`` does not look. Discovery is not scheduled.
``python -m discovery once`` asks every list one time and exits.
One look does not sleep, and it does not arrange another look.

``discovery.loop.run_discovery`` is kept for a future scheduled look. The once
path does not call it.
"""

import os
import sys
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row
from redis import Redis
from rq import Queue

from config import env as envfile
from config.loader import load_discovery_credentials
from discovery.poll import poll_once
from discovery.taste import taste_from_environ
from ledger import ensure_schema
from rail import QUEUE_NAME, SERIALIZER


def main(argv: list[str] | None = None) -> int:
    envfile.load_env()
    command = argv[0] if argv else ""
    if command == "":
        return 0
    if command != "once":
        return 2
    creds = load_discovery_credentials()
    taste = taste_from_environ()
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is not set")
    redis_url = os.environ.get("REDIS_URL", "").strip()
    queue = (
        Queue(QUEUE_NAME, connection=Redis.from_url(redis_url), serializer=SERIALIZER)
        if redis_url
        else None
    )

    def open_book():
        return psycopg.connect(database_url, row_factory=dict_row)

    with open_book() as conn:
        ensure_schema(conn)

    poll_once(*creds, open_book, queue, now=datetime.now(timezone.utc), taste=taste)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
