"""Validator agent: completeness, arithmetic and consistency rules on the golden record (all deterministic)."""
from __future__ import annotations

import re
import time

from cargoledger.state import ShipmentState, finding, step

A = "Validator"


def validate(record: dict, extraction: dict | None = None, doc: dict | None = None) -> list[dict]:
    f = []
    for w in (doc or {}).get("warnings", []):
        f.append(finding("critical", "unreadable_page", w, agent=A))
    for path, label in (("invoice_number", "Invoice number"), ("shipper", "Shipper"), ("consignee", "Consignee")):
        if not record.get(path):
            f.append(finding("critical", "missing", f"{label} is missing.", field=path, agent=A))
    r = record.get("routing") or {}
    for key, label in (("pol", "Port of loading"), ("pod", "Port of discharge")):
        if not r.get(key):
            f.append(finding("critical", "missing", f"{label} is missing.", field=f"routing.{key}", agent=A))
    goods = record.get("goods") or []
    if not goods:
        f.append(finding("critical", "missing", "No goods lines found.", field="goods", agent=A))
    p = record.get("packing") or {}
    gross, net = p.get("gross_weight_kg"), p.get("net_weight_kg")
    if not gross:
        f.append(finding("warning", "missing", "Gross weight is missing (needed on the Bill of Lading).", field="packing.gross_weight_kg", agent=A))
    if gross and net and net > gross:
        f.append(finding("critical", "net_gt_gross", f"Net weight ({net:,.1f} kg) is greater than gross weight ({gross:,.1f} kg).",
                         field="packing.net_weight_kg", agent=A))
    total = 0.0
    for i, g in enumerate(goods):
        q, u, t = g.get("quantity"), g.get("unit_price"), g.get("total_value")
        if q and u and t and abs(q * u - t) > max(1.0, 0.01 * t):
            f.append(finding("warning", "line_math", f"Line {i + 1}: {q:,.0f} × {u:,.2f} = {q * u:,.2f}, but the line total says {t:,.2f}.",
                             field=f"goods.{i}.total_value", agent=A))
        if t is None:
            f.append(finding("warning", "missing", f"Line {i + 1} ('{g.get('description')}') has no value.", field=f"goods.{i}.total_value", agent=A))
        total += t or 0
        hs = g.get("hs_code")
        if hs and not re.fullmatch(r"\d{4}(\.\d{2}(\d{2})?)?", str(hs)):
            f.append(finding("warning", "hs_format", f"Line {i + 1}: '{hs}' is not a valid HS code format (e.g. 8479.50).",
                             field=f"goods.{i}.hs_code", agent=A))
    declared = record.get("total_invoice_value")
    if declared and total and abs(declared - total) > max(1.0, 0.01 * declared) and declared >= 0.95 * total:  # big under-declaration: Risk agent
        f.append(finding("warning", "total_mismatch", f"Declared invoice total {declared:,.2f} differs from the sum of the lines {total:,.2f} "
                         f"({(declared - total) / total:+.1%}).", field="total_invoice_value", agent=A))
    for path in (extraction or {}).get("unverified", []):
        f.append(finding("warning", "not_in_source", f"'{path}' was not found verbatim in the source document; check it.", field=path, agent=A))
    for d in (extraction or {}).get("cross_check", []):
        f.append(finding("warning", "ai_vs_parser", f"'{d['field']}': Gemini read {d['ai']!r}, the rule-based parser read {d['parser']!r}.",
                         field=d["field"], agent=A))
    return f


def validation_node(state: ShipmentState) -> dict:
    t0 = time.time()
    found = validate(state["record"], state.get("extraction"), state.get("doc"))
    crit = sum(1 for x in found if x["severity"] == "critical")
    warn = sum(1 for x in found if x["severity"] == "warning")
    summary = "All completeness and consistency rules passed." if not found else f"{crit} critical, {warn} warning(s)."
    return {"validation": found,
            "trace": step(A, "validate_record", summary, t0, status="bad" if crit else ("warn" if warn else "ok"), details=found)}
