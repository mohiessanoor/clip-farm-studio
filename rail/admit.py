"""File one pending job and hang its ticket. The till and discovery both call this."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from redis.exceptions import RedisError

from domain.job import Job
from ledger import admit_job, delete_pending_job
from rail.worker import run

OpenBook = Callable[[], AbstractContextManager[Any]]

# The till and discovery share this number. Three live seats and three VOD seats.
# A seventh waiting job is refused. RQ kills a cook at the fuse.
WAITING_LIMIT = 6
JOB_TIMEOUT_SECONDS = 2 * 60 * 60


class RailUnreachable(Exception):
    """The ticket was not hung. The pending row was removed."""


def file_job(
    open_book: OpenBook,
    queue: Any,
    job: Job,
    *,
    waiting_limit: int | None,
    job_timeout: int,
    at_front: bool = False,
    on_admitted: Callable[[Any], None] | None = None,
    on_rail_unreachable: Callable[[], None] | None = None,
) -> bool:
    """Insert the row, run ``on_admitted``, then enqueue its id.

    ``on_admitted`` runs in the same book session after the job row exists and
    before Redis sees the ticket, so discovery can mark the candidate first.
    False means the waiting queue is full and nothing was inserted.

    A manual admit by the operator passes ``waiting_limit=None`` (no cap) and
    ``at_front=True`` (the cook takes it before anything already waiting).
    A Redis failure removes the row, runs ``on_rail_unreachable``, and raises
    RailUnreachable. queue is None when the till has no rail: the row stays, with
    no ticket.
    """
    with open_book() as conn:
        admitted = admit_job(conn, job, waiting_limit)
        if admitted and on_admitted is not None:
            on_admitted(conn)
    if not admitted:
        return False
    if queue is None:
        return True
    try:
        if at_front:
            queue.enqueue(run, job.id, job_timeout=job_timeout, at_front=True)
        else:
            queue.enqueue(run, job.id, job_timeout=job_timeout)
    except RedisError as exc:
        # Clear candidate.job_id before deleting the jobs row (FK).
        if on_rail_unreachable is not None:
            on_rail_unreachable()
        with open_book() as conn:
            delete_pending_job(conn, job.id)
        raise RailUnreachable("rail unreachable") from exc
    return True
