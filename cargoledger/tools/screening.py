"""Party screening and controlled-goods lookups (demo lists in data/; all listed entities are fictional)."""
from __future__ import annotations

import csv
import re
from difflib import SequenceMatcher
from functools import lru_cache

from cargoledger import config

SUFFIXES = r"\b(ltd|llc|inc|fze|gmbh|pte|pvt|co|corp|limited|company|plc|sa|ag|bv)\b"


def _clean(name: str) -> str:
    s = (name or "").lower().split(",")[0]
    s = re.sub(SUFFIXES, " ", s)
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", s).split())


@lru_cache(maxsize=1)
def denied() -> list[dict]:
    with open(config.DATA_DIR / "denied_parties.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def controlled() -> list[dict]:
    with open(config.DATA_DIR / "controlled_hs.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def screen_party(name: str | None) -> dict | None:
    """Fuzzy match against the screening list; returns the best hit above 0.85 similarity."""
    if not name:
        return None
    me = _clean(name)
    best = None
    for row in denied():
        score = SequenceMatcher(None, me, _clean(row["name"])).ratio()
        if score >= 0.85 and (best is None or score > best["score"]):
            best = {**row, "score": round(score, 2)}
    return best


def controlled_goods(hs_code: str | None) -> dict | None:
    if not hs_code:
        return None
    digits = str(hs_code).replace(".", "")
    for row in controlled():
        if digits.startswith(row["prefix"]):
            return row
    return None
