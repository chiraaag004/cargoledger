"""Gemini access (optional). Everything in CargoLedger also runs without a model: see config.llm_enabled()."""
from __future__ import annotations

from functools import lru_cache

from cargoledger import config


@lru_cache(maxsize=1)
def get_llm():
    if not config.llm_enabled():
        raise RuntimeError("Gemini is not configured (set GOOGLE_API_KEY, or LLM_MODE=offline to silence this)")
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(model=config.GEMINI_MODEL, temperature=0, google_api_key=config.GOOGLE_API_KEY)


def mode_label() -> str:
    return f"Gemini ({config.GEMINI_MODEL}) + rule checks" if config.llm_enabled() else "Offline (rule-based parser, no AI calls)"
