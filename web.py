"""Backward-compatible wrapper re-exporting FastAPI `app` and `create_web_app` from `main.py`."""

from main import app, create_web_app

__all__ = ["app", "create_web_app"]
