"""stdio JSON-RPC MCP surface. Tools read; they do not cook or post."""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

import psycopg
from psycopg.rows import dict_row

from operator_mcp.tools import call_tool, tool_specs


def serve(
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    *,
    database_url: str,
) -> None:
    """Run the inspect loop. The composition root supplies ``database_url``; this module does not read the environment."""
    url = (database_url or "").strip()
    if not url:
        raise RuntimeError("database_url is required")
    incoming = stdin if stdin is not None else sys.stdin
    outgoing = stdout if stdout is not None else sys.stdout
    for raw in incoming:
        line = raw.strip()
        if not line:
            continue
        message = json.loads(line)
        reply = _handle(message, url)
        if reply is not None:
            outgoing.write(json.dumps(reply) + "\n")
            outgoing.flush()


def _handle(message: dict[str, Any], database_url: str) -> dict[str, Any] | None:
    method = message.get("method")
    request_id = message.get("id")
    if method == "notifications/initialized" or request_id is None:
        return None
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "clip-farm-operator", "version": "1"},
            },
        }
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {"tools": list(tool_specs())},
        }
    if method == "tools/call":
        params = message.get("params") or {}
        name = str(params.get("name") or "")
        arguments = params.get("arguments") or {}
        try:
            with psycopg.connect(database_url, row_factory=dict_row) as conn:
                result = call_tool(conn, name, arguments)
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": -32000, "message": str(exc)},
            }
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(_jsonable(result))}],
                "isError": False,
            },
        }
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": -32601, "message": f"method not found: {method}"},
    }


def _jsonable(value: object) -> object:
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return value
