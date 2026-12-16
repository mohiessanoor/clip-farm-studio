"""Operator search bar. OpenClaw classifies. Confirm gates stay authoritative."""

from __future__ import annotations

import html
import uuid

from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse

from domain.job import job_new
from domain.source import SourceError, url_source
from rail import RailUnreachable, file_job
from rail.admit import JOB_TIMEOUT_SECONDS
from ui.openclaw import (
    CapabilityError,
    ConfirmationRequiredError,
    Intent,
    UnanswerableQueryError,
    attach_watch,
    clear_results,
    watch_board_html,
    watch_card_html,
    confirm_link_admission,
    execute_file_sync,
    file_confirm_html,
    grant_file_sync,
    is_clear_command,
    link_confirm_html,
    prepare_link_admission,
    resolve_operator_intent,
    unanswerable_html,
)


def mount_search(app: FastAPI) -> None:
    @app.post("/search")
    def search_bar(q: str = Form(...)) -> HTMLResponse:
        from door.api import db_connection

        # Result-surface reset — not a fifth intent, not an MCP tool.
        if is_clear_command(q):
            return HTMLResponse(clear_results())

        try:
            classified = resolve_operator_intent(q)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if classified.intent is Intent.QUERY:
            from door.search_policy import run_openclaw_query
            from local_qwen import default_client
            from ui.openclaw import inspect_mcp_call

            with db_connection(app) as conn:
                try:
                    answered = run_openclaw_query(
                        conn,
                        classified.target or q,
                        call_mcp=inspect_mcp_call(conn),
                        qwen_client=default_client(),
                    )
                    return HTMLResponse(answered.html)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                except UnanswerableQueryError:
                    return HTMLResponse(unanswerable_html())
                except Exception:
                    return HTMLResponse(unanswerable_html())

        if classified.intent is Intent.WATCH:
            from door.api import db_connection
            from ledger import fetch_job

            job_id = (classified.target or "").strip()
            with db_connection(app) as conn:
                if job_id:
                    job = fetch_job(conn, job_id)
                    status, current_step, error = _watch_fields(job)
                    try:
                        handle = attach_watch(
                            job_id,
                            status=status,
                            current_step=current_step,
                            error=error,
                        )
                    except ValueError as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
                    return HTMLResponse(handle.html)
                # Bare "watch": one board SSE. Membership is this paint order.
                rows = conn.execute(
                    """
                    SELECT id
                    FROM jobs
                    WHERE status IN ('PROCESSING', 'PENDING')
                    ORDER BY status = 'PROCESSING' DESC, updated_at DESC
                    """
                ).fetchall()
                job_ids = [str(row["id"]) for row in rows]
                if not job_ids:
                    return HTMLResponse(
                        "<p>No open jobs to watch. Admit a source, then type "
                        "<code>watch</code>.</p>"
                    )
                cards: list[str] = []
                for open_id in job_ids:
                    status, current_step, error = _watch_fields(fetch_job(conn, open_id))
                    try:
                        cards.append(
                            watch_card_html(
                                open_id,
                                status=status,
                                current_step=current_step,
                                error=error,
                            )
                        )
                    except ValueError as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
            return HTMLResponse(watch_board_html(job_ids, cards))

        if classified.intent is Intent.LINK:
            try:
                pending = prepare_link_admission(classified.target)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            app.state.pending_link = pending
            return HTMLResponse(link_confirm_html(pending.target))

        try:
            grant = grant_file_sync(classified.target)
        except (OSError, ValueError) as exc:
            return HTMLResponse(
                f"<p>{html.escape(str(exc), quote=True)}</p>",
                status_code=400,
            )
        app.state.file_grant = grant
        return HTMLResponse(file_confirm_html(grant.clip_path))

    @app.post("/search/confirm")
    def confirm_link(url: str = Form(...), confirmed: str = Form("true")) -> HTMLResponse:
        pending = getattr(app.state, "pending_link", None)
        if pending is None or pending.target != url:
            pending = prepare_link_admission(url)
        try:
            job_id = confirm_link_admission(
                pending,
                confirmed=confirmed.strip().lower() == "true",
                admit=lambda target: _admit_url(app, target),
            )
        except ConfirmationRequiredError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        app.state.pending_link = None
        return HTMLResponse(f"<p>Admitted <code>{job_id}</code>.</p>")

    @app.post("/search/file")
    def attach_file(clip_path: str = Form(...)) -> HTMLResponse:
        try:
            grant = grant_file_sync(clip_path)
        except (OSError, ValueError) as exc:
            return HTMLResponse(
                f"<p>{html.escape(str(exc), quote=True)}</p>",
                status_code=400,
            )
        app.state.file_grant = grant
        return HTMLResponse(file_confirm_html(grant.clip_path))

    @app.post("/search/file/confirm")
    def confirm_file(clip_path: str = Form(...), confirmed: str = Form("true")) -> HTMLResponse:
        grant = getattr(app.state, "file_grant", None)
        if grant is None:
            grant = grant_file_sync(clip_path)
            app.state.file_grant = grant
        sync_fn = app.state.sync_clip
        if sync_fn is None:
            raise HTTPException(status_code=503, detail="sync is not configured")
        try:
            execute_file_sync(
                grant,
                clip_path=clip_path,
                confirmed=confirmed.strip().lower() == "true",
                sync_fn=sync_fn,
            )
        except ConfirmationRequiredError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except CapabilityError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return HTMLResponse("<p>Clip sent to the VPS.</p>")


def _watch_fields(job: object) -> tuple[str | None, str | None, str | None]:
    if job is None:
        return None, None, None
    status = getattr(job, "status", None)
    step = getattr(job, "current_step", None)
    return (
        None if status is None else status.value,
        None if step is None else step.value,
        getattr(job, "error", None),
    )


def _admit_url(app: FastAPI, target: str) -> str:
    from door.api import db_connection

    try:
        source = url_source(target)
    except SourceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job = job_new(uuid.uuid4().hex, source)
    try:
        # A pasted link is the operator's own choice: no waiting cap, and the
        # cook takes it before anything already waiting. The cap bounds
        # discovery and POST /jobs, not a confirmed manual admit.
        file_job(
            lambda: db_connection(app),
            app.state.queue,
            job,
            waiting_limit=None,
            at_front=True,
            job_timeout=JOB_TIMEOUT_SECONDS,
        )
    except RailUnreachable as exc:
        raise HTTPException(status_code=503, detail="rail unreachable") from exc
    return job.id
