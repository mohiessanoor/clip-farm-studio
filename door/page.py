"""The till's one page. Jinja + HTMX. Does not cook."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

_TEMPLATES = Jinja2Templates(
    directory=str(Path(__file__).resolve().parents[1] / "ui" / "templates")
)


def mount_page(app: FastAPI) -> None:
    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        response = _TEMPLATES.TemplateResponse(request, "index.html")
        # pywebview keeps a document; avoid a stale clear/watch script after edits.
        response.headers["Cache-Control"] = "no-store"
        return response
