"""Eval harness report read model. Structured records only. Does not cook."""

from typing import Any

import psycopg

from ledger.eval_reports import search_eval_reports as _search_eval_reports

Connection = psycopg.Connection[Any]


def search_eval_reports(
    conn: Connection,
    *,
    needle: str | None = None,
    fixture_id: str | None = None,
) -> tuple[dict[str, Any], ...]:
    return _search_eval_reports(conn, needle=needle, fixture_id=fixture_id)
