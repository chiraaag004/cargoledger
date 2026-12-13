"""Quoting agent: route -> freight quotation from the rate sheet."""
from __future__ import annotations

import time

from cargoledger.state import ShipmentState, step
from cargoledger.tools.rates import quote


def make_quote(record: dict) -> dict:
    r, p = record.get("routing") or {}, record.get("packing") or {}
    return quote(r.get("pol"), r.get("pod"), r.get("container_type"), p.get("volume_cbm"), p.get("gross_weight_kg"))


def quoting_node(state: ShipmentState) -> dict:
    t0 = time.time()
    q = make_quote(state["record"])
    if q["ok"]:
        summary = f"{q['pol']} → {q['pod']} ({q['mode']}, {q['basis']}): {q['total']:,.2f} {q['currency']}, {q['transit_days']} days transit"
    else:
        summary = q["error"]
    return {"quote": q, "trace": step("Quoting", "lookup_rate", summary, t0, status="ok" if q["ok"] else "warn", details=q)}
