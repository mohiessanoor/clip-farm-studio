"""One worker shift. python -m rail"""

import os

from redis import Redis
from rq import SimpleWorker

from rail import QUEUE_NAME, SERIALIZER


def main() -> None:
    """One worker, one job at a time.

    The default shift finishes the tickets already on the rail and exits.
    Compose sets WORKER_BURST=false so the same command waits for the next ticket.
    """
    redis_url = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
    burst = os.environ.get("WORKER_BURST", "true").lower() != "false"
    connection = Redis.from_url(redis_url)
    worker = SimpleWorker([QUEUE_NAME], connection=connection, serializer=SERIALIZER)
    worker.work(burst=burst, logging_level="ERROR")


if __name__ == "__main__":
    main()
