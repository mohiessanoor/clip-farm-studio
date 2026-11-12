"""One worker shift. python -m rail"""

import os

from redis import Redis
from rq import SimpleWorker

from rail import QUEUE_NAME, SERIALIZER


def main() -> None:
    """One worker, one job at a time, then exit when the queue is empty."""
    redis_url = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
    connection = Redis.from_url(redis_url)
    worker = SimpleWorker([QUEUE_NAME], connection=connection, serializer=SERIALIZER)
    worker.work(burst=True, logging_level="ERROR")


if __name__ == "__main__":
    main()
