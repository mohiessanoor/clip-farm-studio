"""Promote a worthy candidate through the same filing rule as POST /jobs."""

import uuid
from dataclasses import replace
from datetime import timedelta, timezone

from discovery.seats import LIVE_SEATS, VOD_SEATS, next_spare
from discovery.window import SEARCH_HORIZON_HOURS
from domain.candidate import Candidate, CandidateError, CandidateKind, CandidateState
from domain.job import job_new
from domain.source import url_source
from ledger import (
    count_completed_look,
    fetch_candidate_by_job,
    latest_discovered_at,
    mark_candidate,
    recent_admitted,
    seated_in_look,
    worthy_in_look,
)
from rail.admit import JOB_TIMEOUT_SECONDS, WAITING_LIMIT, OpenBook, RailUnreachable, file_job

_SEATS = {CandidateKind.LIVE: LIVE_SEATS, CandidateKind.VOD: VOD_SEATS}


def admit_candidate(
    open_book: OpenBook,
    queue: object,
    candidate: Candidate,
    *,
    waiting_limit: int = WAITING_LIMIT,
    job_timeout: int = JOB_TIMEOUT_SECONDS,
) -> Candidate:
    """File a job for a worthy candidate. The candidate row stays a candidate.

    A full queue or a dead rail leaves the candidate worthy and files nothing.
    """
    if candidate.state is not CandidateState.WORTHY:
        raise CandidateError("only a worthy candidate can be admitted")
    job = job_new(uuid.uuid4().hex, url_source(candidate.url))
    admitted = replace(candidate, state=CandidateState.ADMITTED, job_id=job.id)

    def mark(conn: object) -> None:
        mark_candidate(conn, admitted)

    def revert() -> None:
        with open_book() as conn:
            mark_candidate(conn, candidate)

    try:
        filed = file_job(
            open_book,
            queue,
            job,
            waiting_limit=waiting_limit,
            job_timeout=job_timeout,
            on_admitted=mark,
            on_rail_unreachable=revert,
        )
    except RailUnreachable:
        return candidate
    if not filed:
        return candidate
    return admitted


def replace_failed_stream(
    open_book: OpenBook,
    queue: object,
    job_id: str,
    *,
    reason: str,
) -> Candidate | None:
    """Seat the next worthy stream of the same kind when a discovered cook fails.

    A live failure takes the next live spare. A VOD failure takes the next VOD.
    That kind is finished when the latest look has its three completed cooks.
    A failed cook is not one of those. A job that was not discovered is not replaced.
    A full waiting queue leaves the spare worthy. Failed shows still hold the match;
    only non-failed seats count toward the platform cap.
    """
    if not reason.strip():
        return None
    with open_book() as conn:
        failed = fetch_candidate_by_job(conn, job_id)
        if failed is None:
            return None
        look = latest_discovered_at(conn)
        if look is None or failed.discovered_at != look:
            return None
        if count_completed_look(conn, look, failed.kind) >= _SEATS[failed.kind]:
            return None
        seated = seated_in_look(conn, look, failed.kind)
        if len(seated) >= _SEATS[failed.kind]:
            return None
        # same_show block is the search horizon, not only this look's seats.
        floor = look.astimezone(timezone.utc) - timedelta(hours=SEARCH_HORIZON_HOURS)
        spare = next_spare(
            worthy_in_look(conn, look, failed.kind),
            held=recent_admitted(conn, floor),
            seated=seated,
        )
    if spare is None:
        return None
    seated = admit_candidate(open_book, queue, spare)
    if seated.state is not CandidateState.ADMITTED:
        return None
    return seated
