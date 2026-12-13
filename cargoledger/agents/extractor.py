"""Extractor agent: source PDF -> golden record.

With Gemini: the model reads the document into the ShipmentRecord schema, and the deterministic parser reads it
independently; disagreements are reported. Without Gemini: the parser's record is used. Either way, every
extracted value is then looked up in the document text (evidence check) so the reviewer can see which values
are backed by the source and which are not."""
from __future__ import annotations

import re
import time

from cargoledger import config
from cargoledger.models import ShipmentRecord, normalise
from cargoledger.state import ShipmentState, step
from cargoledger.tools.offline_parser import number, parse
from cargoledger.tools.pdf_text import read_pdf

SCALARS = ["invoice_number", "invoice_date", "shipper", "consignee", "notify_party", "incoterms", "currency",
           "total_invoice_value", "packing.package_count", "packing.package_type", "packing.gross_weight_kg",
           "packing.net_weight_kg", "packing.volume_cbm", "packing.marks", "routing.pol", "routing.pod",
           "routing.place_of_receipt", "routing.place_of_delivery", "routing.container_type", "routing.freight_terms",
           "routing.vessel"]
LINE_FIELDS = ["description", "hs_code", "country_of_origin", "quantity", "unit_price", "total_value"]

PROMPT = """You are a logistics documentation specialist. Build the shipment record from the document below.
Rules:
- Copy values exactly as written; if a field is absent, return null. Never invent data.
- HS codes, invoice numbers and references are STRINGS: keep "8479.50" exactly (no dropping trailing zeros).
- Weights in kg, volume in cubic metres. Amounts as plain numbers without currency symbols or thousands separators.
- One goods line per row of the goods table.

Document:
{text}"""


def get(rec: dict, path: str):
    cur = rec
    for p in path.split("."):
        cur = (cur or {}).get(p)
    return cur


def fields(rec: dict):
    """(path, value) for every scalar field, including goods lines."""
    for p in SCALARS:
        yield p, get(rec, p)
    for i, g in enumerate(rec.get("goods") or []):
        for f in LINE_FIELDS:
            yield f"goods.{i}.{f}", g.get(f)


def evidence(rec: dict, text: str) -> dict:
    """path -> True (found in the source text), False (not found), None (empty field)."""
    flat = " ".join(text.lower().split())
    nums = {round(n, 4) for n in (number(m) for m in re.findall(r"-?\d[\d,]*(?:\.\d+)?", text)) if n is not None}
    out = {}
    for path, val in fields(rec):
        if val in (None, ""):
            out[path] = None
        elif path == "currency":
            sym = {"USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "JPY": "¥"}.get(str(val).upper(), "\0")
            out[path] = str(val).lower() in flat or sym in text
        elif isinstance(val, (int, float)):
            out[path] = round(float(val), 4) in nums
        else:
            parts = [p.strip() for p in str(val).lower().split(",") if p.strip()]
            out[path] = all(" ".join(p.split()) in flat for p in parts)
    return out


def _same(a, b) -> bool:
    if a in (None, "") and b in (None, ""):
        return True
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        na, nb = number(a), number(b)
        return na is not None and nb is not None and abs(na - nb) <= max(0.01, 0.005 * abs(nb))
    norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())
    return norm(a) == norm(b) or norm(a) in norm(b) or norm(b) in norm(a)


def cross_check(ai: dict, parser: dict) -> list[dict]:
    diffs = []
    for path, val in fields(ai):
        if path.startswith("goods.") and int(path.split(".")[1]) >= len(parser.get("goods") or []):
            continue
        other = get(parser, path) if not path.startswith("goods.") else (parser["goods"][int(path.split(".")[1])].get(path.split(".")[2]))
        if other in (None, "") or _same(val, other):
            continue
        diffs.append({"field": path, "ai": val, "parser": other})
    if len(ai.get("goods") or []) != len(parser.get("goods") or []) and parser.get("goods"):
        diffs.append({"field": "goods", "ai": f"{len(ai['goods'])} lines", "parser": f"{len(parser['goods'])} lines"})
    return diffs


def extraction_node(state: ShipmentState) -> dict:
    t0 = time.time()
    pdf = read_pdf(state["source_bytes"])
    doc = {"text": pdf.text, "method": pdf.method, "pages": pdf.pages, "ocr_pages": pdf.ocr_pages, "warnings": pdf.warnings}
    log = step("Document reader", "read_pdf", f"{pdf.pages} page(s) via {pdf.method}; {len(pdf.text.splitlines())} text rows"
               + (f"; OCR on page {', '.join(map(str, pdf.ocr_pages))}" if pdf.ocr_pages else ""), t0,
               kind="ai" if "Gemini" in pdf.method else "rule", status="warn" if pdf.warnings else "ok")
    t1 = time.time()
    parsed = normalise(parse(pdf))
    method, record, diffs, note = "Rule-based parser", parsed, [], ""
    if config.llm_enabled() and pdf.text.strip():
        try:
            from langchain_core.prompts import ChatPromptTemplate

            from cargoledger.llm import get_llm

            chain = ChatPromptTemplate.from_messages([("human", PROMPT)]) | get_llm().with_structured_output(ShipmentRecord)
            ai = normalise(chain.invoke({"text": pdf.text}).model_dump())
            record, method = ai, f"Gemini ({config.GEMINI_MODEL})"
            diffs = cross_check(ai, parsed)
        except Exception as e:  # model down, quota, bad JSON: fall back, and say so
            note = f"Gemini call failed ({type(e).__name__}: {str(e)[:120]}); used the rule-based parser instead."
    ev = evidence(record, pdf.text)
    unverified = [p for p, ok in ev.items() if ok is False]
    filled = sum(1 for v in ev.values() if v is not None)
    summary = (f"{method}: {filled} fields, {len(record['goods'])} goods lines; "
               f"{filled - len(unverified)}/{filled} values found verbatim in the document")
    if diffs:
        summary += f"; {len(diffs)} disagreement(s) with the rule-based parser"
    if note:
        summary += f". {note}"
    log += step("Extractor", "extract_record", summary, t1, kind="ai" if method.startswith("Gemini") else "rule",
                status="warn" if (unverified or diffs or note) else "ok",
                details={"unverified": unverified, "cross_check": diffs})
    return {"doc": doc, "record": record,
            "extraction": {"method": method, "evidence": ev, "unverified": unverified, "cross_check": diffs, "note": note},
            "trace": log}
