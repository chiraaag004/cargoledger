"""HS classification and duty-rate lookup against data/hs_reference.csv.

Classification is a weighted keyword match (IDF-weighted token overlap between the item description and each
reference entry's description + keywords). It returns the best code, the runner-ups and a confidence, so a weak
match is shown to the reviewer instead of silently trusted. When Gemini is configured it may re-rank the top
candidates, but it can only choose a code that exists in the reference table."""
from __future__ import annotations

import csv
import math
import re
from functools import lru_cache

from cargoledger import config

STOP = {"of", "and", "the", "for", "with", "a", "an", "or", "in", "to", "other", "not", "nes", "set", "sets", "kind",
        "type", "used", "than", "by", "its", "their", "over", "under", "exceeding", "made", "new"}


def _stem(w: str) -> str:
    for suf in ("ies", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def tokens(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", (text or "").lower()) if w not in STOP and len(w) > 1]


@lru_cache(maxsize=1)
def table() -> list[dict]:
    with open(config.DATA_DIR / "hs_reference.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["duty_rate"] = float(r["duty_rate"])
        r["_tok"] = set(tokens(r["description"] + " " + r["keywords"]))
    return rows


@lru_cache(maxsize=1)
def _idf() -> dict[str, float]:
    rows = table()
    df: dict[str, int] = {}
    for r in rows:
        for t in r["_tok"]:
            df[t] = df.get(t, 0) + 1
    return {t: math.log(1 + len(rows) / c) for t, c in df.items()}


def candidates(description: str, k: int = 5) -> list[dict]:
    q = set(tokens(description))
    if not q:
        return []
    idf = _idf()
    q_weight = sum(idf.get(t, 1.0) for t in q)
    scored = []
    for r in table():
        hit = q & r["_tok"]
        if not hit:
            continue
        score = sum(idf.get(t, 1.0) for t in hit) / q_weight
        scored.append((score, r))
    scored.sort(key=lambda s: -s[0])
    return [{"hs_code": r["hs_code"], "description": r["description"], "duty_rate": r["duty_rate"], "score": round(s, 3)}
            for s, r in scored[:k]]


def classify(description: str) -> dict:
    """Best HS code for a description. confidence = match score, lowered when the runner-up is nearly as good."""
    cands = candidates(description)
    if not cands:
        return {"hs_code": None, "confidence": 0.0, "source": "no match in reference table", "alternatives": []}
    best = cands[0]
    margin = best["score"] - (cands[1]["score"] if len(cands) > 1 else 0)
    conf = round(min(1.0, best["score"] * (0.6 + min(margin, 0.4))), 2)
    out = {"hs_code": best["hs_code"], "reference": best["description"], "duty_rate": best["duty_rate"], "confidence": conf,
           "source": "keyword match on reference table", "alternatives": cands[1:4]}
    if config.llm_enabled() and len(cands) > 1 and conf < 0.8:
        pick = _llm_rerank(description, cands)
        if pick:
            out.update(pick)
    return out


def _llm_rerank(description: str, cands: list[dict]) -> dict | None:
    try:
        from pydantic import BaseModel, Field

        from cargoledger.llm import get_llm

        class Choice(BaseModel):
            hs_code: str = Field(description="One of the candidate codes, copied exactly")
            reason: str = Field(description="One short sentence")

        listing = "\n".join(f"{c['hs_code']}: {c['description']}" for c in cands)
        res = get_llm().with_structured_output(Choice).invoke(
            "You are a customs classification specialist. Pick the single best HS code for the item from the "
            f"candidates. Answer only with a code from the list.\nItem: {description}\nCandidates:\n{listing}")
        chosen = next((c for c in cands if c["hs_code"] == str(res.hs_code).strip()), None)
        if not chosen:
            return None
        return {"hs_code": chosen["hs_code"], "reference": chosen["description"], "duty_rate": chosen["duty_rate"],
                "confidence": max(0.75, chosen["score"]), "source": f"Gemini re-ranked reference candidates: {res.reason}"}
    except Exception:
        return None


def duty_rate(hs_code: str | None) -> tuple[float | None, str]:
    """Rate for a code: exact entry, else same 4-digit heading, else same chapter average."""
    if not hs_code:
        return None, "no HS code"
    code = str(hs_code).strip()
    rows = table()
    for r in rows:
        if r["hs_code"] == code:
            return r["duty_rate"], f"reference table, exact code {code}"
    head = code.replace(".", "")[:4]
    same_head = [r for r in rows if r["hs_code"].replace(".", "")[:4] == head]
    if same_head:
        return same_head[0]["duty_rate"], f"reference table, heading {head}"
    chap = head[:2]
    same_chap = [r["duty_rate"] for r in rows if r["hs_code"][:2] == chap]
    if same_chap:
        return round(sum(same_chap) / len(same_chap), 3), f"chapter {chap} average (code not in table)"
    return None, "code not in reference table"
