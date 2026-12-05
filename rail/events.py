"""Shout that a row changed. A missed shout does not change the row."""

import json

from domain.job import Job, job_snapshot


def job_events_channel(job_id: str) -> str:
    return f"studio:job:{job_id}"


def announce(job: Job, redis_url: str | None = None) -> None:
    """Tell listeners the row changed. A missed shout does not change the row.

    The worker leaves redis_url out and uses its own. The till's sweeper passes the till's.
    """
    if redis_url is None:
        from rail.worker import _redis_url

        redis_url = _redis_url()
    if not redis_url:
        return
    from redis import Redis

    client = Redis.from_url(redis_url)
    try:
        client.publish(job_events_channel(job.id), json.dumps(job_snapshot(job)))
    except Exception:
        return
    finally:
        client.close()

