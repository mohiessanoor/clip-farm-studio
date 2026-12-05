"""Process entry. uvicorn door.main:app"""

from door.api import app, create_app

__all__ = ["app", "create_app"]
