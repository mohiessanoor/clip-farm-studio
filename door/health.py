"""Liveness. The till is up."""

from fastapi import FastAPI


def mount_health(app: FastAPI) -> None:
    @app.get("/health")
    def health_check():
        return {"ok": True}
