"""Entry point for hosting (Render, Railway): the host runs

    uvicorn main:app --host 0.0.0.0 --port $PORT

Locally, use  python run.py  instead (it also opens the browser)."""
from web.server import app  # noqa: F401
