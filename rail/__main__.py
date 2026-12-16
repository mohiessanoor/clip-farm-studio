"""One worker shift. python -m rail"""

import os
import sys

from redis import Redis
from rq import SimpleWorker

from config import env as envfile
from config.loader import load_worker_credentials
from rail import QUEUE_NAME, SERIALIZER, UPLOAD_QUEUE_NAME, configure_worker_credentials


def queue_name_for(argv: list[str]) -> str:
    """python -m rail upload listens only to the upload queue. Anything else is the cook queue."""
    return UPLOAD_QUEUE_NAME if argv[:1] == ["upload"] else QUEUE_NAME


def main() -> None:
    """One worker, one job at a time.

    The default shift finishes the tickets already on the rail and exits.
    Compose sets WORKER_BURST=false so the same command waits for the next ticket.
    """
    envfile.load_env()
    creds = load_worker_credentials()
    configure_worker_credentials(creds)
    redis_url = (
        creds.rail.redis_url if creds.rail is not None and creds.rail.redis_url else None
    ) or "redis://127.0.0.1:6379/0"
    burst = os.environ.get("WORKER_BURST", "true").lower() != "false"
    connection = Redis.from_url(redis_url)
    worker = SimpleWorker([queue_name_for(sys.argv[1:])], connection=connection, serializer=SERIALIZER)
    worker.work(burst=burst, logging_level="ERROR")


if __name__ == "__main__":
    main()
