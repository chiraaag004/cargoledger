"""Customs agent: classify lines without an HS code, look up duty rates, compute the duty estimate."""
from __future__ import annotations

import copy
import re
import time

from cargoledger.state import ShipmentState, step
from cargoledger.tools import hs_lookup

AUTO_ACCEPT = 0.75  # below this a suggested code is marked for the reviewer


def assess(record: dict, classify_missing: bool = True) -> tuple[dict, dict]:
    """Returns (record with HS codes filled in, customs entry). Codes already on the invoice are never replaced."""
    rec = copy.deepcopy(record)
    lines, total_duty, total_value = [], 0.0, 0.0
    for i, g in enumerate(rec.get("goods") or []):
        hs = (g.get("hs_code") or "").strip()
        info = {"line": i, "description": g.get("description"), "hs_code": hs or None, "origin": "invoice", "confidence": 1.0,
                "alternatives": [], "needs_review": False}
        if not re.fullmatch(r"\d{4}(\.\d{2}(\d{2})?)?", hs) and classify_missing:
            c = hs_lookup.classify(g.get("description") or "")
            info.update({"hs_code": c["hs_code"], "origin": c["source"], "confidence": c["confidence"],
                         "reference": c.get("reference"), "alternatives": c.get("alternatives", []),
                         "needs_review": c["hs_code"] is None or c["confidence"] < AUTO_ACCEPT})
            g["hs_code"] = c["hs_code"]
        rate, rate_src = hs_lookup.duty_rate(info["hs_code"])
        value = g.get("total_value") or ((g.get("quantity") or 0) * (g.get("unit_price") or 0))
        duty = round(value * (rate or 0), 2)
        info.update({"duty_rate": rate, "rate_source": rate_src, "value": value, "duty": duty})
        if rate is None:
            info["needs_review"] = True
        lines.append(info)
        total_duty += duty
        total_value += value
    digits = re.sub(r"\D", "", rec.get("invoice_number") or "") or "0000"
    entry = {"entry_number": f"CE-{digits[-6:]}", "currency": rec.get("currency") or "USD", "lines": lines,
             "total_value": round(total_value, 2), "total_duty": round(total_duty, 2),
             "effective_rate": round(total_duty / total_value, 4) if total_value else 0.0,
             "classified": sum(1 for l in lines if l["origin"] != "invoice"),
             "needs_review": sum(1 for l in lines if l["needs_review"]),
             "note": "Illustrative duty rates from the demo reference table, not a binding tariff ruling."}
    return rec, entry


def customs_node(state: ShipmentState) -> dict:
    t0 = time.time()
    rec, entry = assess(state["record"])
    summary = (f"{len(entry['lines'])} line(s), {entry['classified']} classified by the agent, {entry['needs_review']} need review; "
               f"duty {entry['total_duty']:,.2f} {entry['currency']} ({entry['effective_rate']:.1%} effective)")
    kind = "ai" if any("Gemini" in str(l["origin"]) for l in entry["lines"]) else "rule"
    return {"record": rec, "customs": entry,
            "trace": step("Customs", "classify_and_rate", summary, t0, kind=kind, status="warn" if entry["needs_review"] else "ok",
                          details=entry["lines"])}
