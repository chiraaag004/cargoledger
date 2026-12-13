"""Settings, read once from the environment (.env in the project root)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:  # python-dotenv is optional
    pass

DATA_DIR = ROOT / "data"
SAMPLES_DIR = ROOT / "samples"
RUNS_DIR = Path(os.getenv("CARGOLEDGER_RUNS", ROOT / "runs"))
CHAIN_DIR = Path(os.getenv("CARGOLEDGER_CHAIN_DIR", ROOT / "chain_data"))

def _on(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() not in ("0", "off", "false", "no", "")


# Hosted? Render and Railway set these variables in every deployment.
ON_RAILWAY = any(os.getenv(v) for v in ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_ENVIRONMENT", "RAILWAY_PROJECT_ID"))
ON_RENDER = any(os.getenv(v) for v in ("RENDER", "RENDER_SERVICE_ID"))
HOSTED = ON_RAILWAY or ON_RENDER

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
# auto: use Gemini when a key is set, fall back to the offline parser if a call fails. offline: never call a model.
# Hosted, the default is offline so public visitors cannot spend a Gemini quota.
LLM_MODE = os.getenv("LLM_MODE", "offline" if HOSTED else "auto").strip().lower()
WEB_SEARCH = os.getenv("WEB_SEARCH", "on").strip().lower() not in ("0", "off", "false", "no")

CHAIN_RPC_URL = os.getenv("CHAIN_RPC_URL", "").strip() or None
PORT = int(os.getenv("PORT", "8000"))
HOST = os.getenv("HOST", "0.0.0.0" if HOSTED else "127.0.0.1")
# Put the saved demo runs back when the app starts with no shipments (a fresh hosted deploy has an empty disk).
DEMO_AUTORESTORE = _on("DEMO_AUTORESTORE", "1" if HOSTED else "0")
# If set, every page asks for this password (any user name). Recommended for a public URL.
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "").strip()
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))


def llm_enabled() -> bool:
    return LLM_MODE != "offline" and bool(GOOGLE_API_KEY)
