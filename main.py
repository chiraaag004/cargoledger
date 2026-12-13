"""Entry point for hosting. Railway's builder (Railpack) sees FastAPI + uvicorn and runs:

    uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}

Locally, use  python run.py  instead (it also opens the browser)."""
from web.server import app  # noqa: F401
