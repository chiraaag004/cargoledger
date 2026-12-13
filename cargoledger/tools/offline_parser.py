"""Deterministic invoice / packing-list parser (no AI).

Used in two ways:
  * as the extractor when no Gemini key is configured (the whole app runs offline), and
  * as an independent cross-check of Gemini's extraction: where the two disagree, the reviewer is told.

It reads the page as rows of cells. 'Label: value' cells are read directly; a bare 'LABEL:' cell takes the
text below it in the same column; the goods table is found from its header row and read column by column."""
from __future__ import annotations

import re
from dataclasses import dataclass

from cargoledger.models import blank_record
from cargoledger.tools.pdf_text import PdfText


@dataclass
class Cell:
    text: str
    x: float | None
    y: float | None = None


LABELS = {  # normalised label -> field path
    "invoice": "invoice_number", "invoice no": "invoice_number", "invoice number": "invoice_number", "inv no": "invoice_number",
    "commercial invoice no": "invoice_number",
    "date": "invoice_date", "invoice date": "invoice_date",
    "shipper": "shipper", "exporter": "shipper", "seller": "shipper", "shipper exporter": "shipper",
    "consignee": "consignee", "importer": "consignee", "buyer": "consignee", "consignee importer": "consignee",
    "notify party": "notify_party", "notify": "notify_party",
    "incoterms": "incoterms", "terms of delivery": "incoterms", "delivery terms": "incoterms",
    "currency": "currency",
    "total invoice value": "total_invoice_value", "invoice total": "total_invoice_value", "total value": "total_invoice_value",
    "grand total": "total_invoice_value",
    "port of loading": "routing.pol", "pol": "routing.pol",
    "port of discharge": "routing.pod", "pod": "routing.pod",
    "place of receipt": "routing.place_of_receipt", "place of delivery": "routing.place_of_delivery",
    "container": "routing.container_type", "container type": "routing.container_type", "equipment": "routing.container_type",
    "freight terms": "routing.freight_terms", "freight": "routing.freight_terms",
    "vessel": "routing.vessel", "vessel voyage": "routing.vessel",
    "total packages": "packing.packages", "packages": "packing.packages", "no of packages": "packing.packages",
    "gross weight": "packing.gross_weight_kg", "total gross weight": "packing.gross_weight_kg",
    "net weight": "packing.net_weight_kg", "total net weight": "packing.net_weight_kg",
    "volume": "packing.volume_cbm", "measurement": "packing.volume_cbm", "total volume": "packing.volume_cbm",
    "marks": "packing.marks", "marks and numbers": "packing.marks", "shipping marks": "packing.marks",
}
NUMERIC = {"total_invoice_value", "packing.gross_weight_kg", "packing.net_weight_kg", "packing.volume_cbm"}
COLS = {  # goods-table header -> line field
    "description": "description", "goods": "description", "item": "description", "description of goods": "description",
    "hs code": "hs_code", "hs": "hs_code", "hscode": "hs_code", "tariff code": "hs_code",
    "origin": "country_of_origin", "country of origin": "country_of_origin", "coo": "country_of_origin",
    "qty": "quantity", "quantity": "quantity",
    "unit price": "unit_price", "price": "unit_price", "rate": "unit_price",
    "value": "total_value", "total": "total_value", "amount": "total_value", "line total": "total_value",
}
STOP_WORDS = ("packing", "total packages", "gross weight", "subtotal", "total invoice", "grand total", "declaration")


def _norm_label(s: str) -> str:
    s = s.lower().replace("#", " no ").replace("/", " ").replace(".", " ").replace("&", " and ")
    s = re.sub(r"[^a-z ]", " ", s)
    s = " ".join(s.split())
    return re.sub(r"\bno no\b", "no", s)


def number(s) -> float | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return float(s)
    m = re.search(r"-?\d[\d,]*(?:\.\d+)?", str(s).replace(" ", ""))
    if not m:
        return None
    try:
        return float(m.group(0).replace(",", ""))
    except ValueError:
        return None


def _rows_from(pdf: PdfText) -> list[list[Cell]]:
    if pdf.spans:
        tol = 8.0 if pdf.ocr_pages else 3.0
        rows, cur, cur_y, cur_page = [], [], None, None
        for s in pdf.spans:
            if cur and (s.page != cur_page or abs(s.y - cur_y) > tol):
                rows.append(sorted(cur, key=lambda c: c.x))
                cur = []
            if not cur:
                cur_y, cur_page = s.y, s.page
            cur.append(Cell(s.text, s.x, s.y))
        if cur:
            rows.append(sorted(cur, key=lambda c: c.x))
        return rows
    rows = []
    for line in pdf.text.splitlines():
        parts = [p.strip() for p in re.split(r"\s\|\s|\t|\s{3,}", line) if p.strip()]
        if parts:
            rows.append([Cell(p, None) for p in parts])
    return rows


def _split_label(text: str) -> tuple[str, str] | None:
    m = re.match(r"^\s*([A-Za-z][A-Za-z #./&()-]{1,40}?)\s*[:：]\s*(.*)$", text)
    if not m:
        return None
    lab = _norm_label(m.group(1))
    return (lab, m.group(2).strip()) if lab in LABELS else None


def _set(rec: dict, path: str, value: str):
    value = value.strip().strip("|").strip()
    if not value:
        return
    if path == "packing.packages":
        n = number(value)
        rec["packing"]["package_count"] = int(n) if n is not None else None
        kind = re.sub(r"^[\d,.\s]+", "", value).strip()
        rec["packing"]["package_type"] = kind or rec["packing"].get("package_type")
        return
    target, key = rec, path
    if "." in path:
        head, key = path.split(".", 1)
        target = rec[head]
    if target.get(key) not in (None, "", "USD") and key != "currency":
        return  # first occurrence wins
    if path in NUMERIC:
        target[key] = number(value)
        if path == "total_invoice_value":
            cur = re.search(r"\b(USD|EUR|GBP|INR|CNY|JPY|AED)\b", value.upper())
            if cur:
                rec["currency"] = cur.group(1)
    elif key == "currency":
        m = re.search(r"\b([A-Z]{3})\b", value.upper())
        target[key] = m.group(1) if m else value
    else:
        target[key] = value


def parse(pdf: PdfText) -> dict:
    rec = blank_record()
    rows = _rows_from(pdf)
    table_at = None
    for i, row in enumerate(rows):
        heads = [_norm_label(c.text.rstrip(":")) for c in row]
        if table_at is None and any(h in ("description", "description of goods", "goods", "item") for h in heads) \
                and any(h in ("qty", "quantity", "value", "amount") for h in heads):
            table_at = i
            continue
        for j, cell in enumerate(row):
            lv = _split_label(cell.text)
            if not lv:
                continue
            lab, val = lv
            path = LABELS[lab]
            if val:
                _set(rec, path, val)
            else:
                below = _value_below(rows, i, j, cell)
                if below:
                    _set(rec, path, below)
    if table_at is not None:
        rec["goods"] = _table(rows, table_at)
    if rec["total_invoice_value"] is None and rec["goods"]:
        vals = [g["total_value"] for g in rec["goods"] if g.get("total_value") is not None]
        rec["_derived_total"] = round(sum(vals), 2) if vals else None
    for g in rec["goods"]:
        if g.get("total_value") is None and g.get("quantity") is not None and g.get("unit_price") is not None:
            g["total_value"] = round(g["quantity"] * g["unit_price"], 2)
    if not rec.get("currency"):
        rec["currency"] = "USD" if "$" in pdf.text else rec.get("currency")
    rec.pop("_derived_total", None)
    return rec


def _value_below(rows, i, j, label_cell) -> str:
    """Collect the text under a bare 'LABEL:' cell, in the same column, until the next label or a blank."""
    lines, last_y = [], label_cell.y
    for k in range(i + 1, min(i + 4, len(rows))):
        row = rows[k]
        cand = None
        if label_cell.x is not None:
            near = [c for c in row if c.x is not None and abs(c.x - label_cell.x) <= 25]
            cand = near[0] if near else None
        elif j < len(row):
            cand = row[j]
        if cand is None or _split_label(cand.text) or cand.text.rstrip().endswith(":"):
            break
        if cand.text.isupper() and len(cand.text.split()) <= 3:  # a section heading such as ROUTING DETAILS
            break
        if last_y is not None and cand.y is not None and cand.y - last_y > 24:  # a blank gap ends the block
            break
        last_y = cand.y
        lines.append(cand.text.strip())
    return ", ".join(lines)


def _table(rows, at) -> list[dict]:
    header = rows[at]
    cols = []
    for c in header:
        key = COLS.get(_norm_label(c.text.rstrip(":")))
        if key:
            cols.append((key, c.x))
    items = []
    for row in rows[at + 1:]:
        text = " ".join(c.text for c in row).lower()
        if any(text.startswith(w) or f" {w}" in text[:30] for w in STOP_WORDS) or any(_split_label(c.text) for c in row):
            break
        if set(text) <= set("-_=| "):
            continue
        line = {"description": None, "hs_code": None, "country_of_origin": None, "quantity": None, "unit_price": None, "total_value": None}
        if all(x is not None for _, x in cols) and all(c.x is not None for c in row):
            for c in row:
                key = min(cols, key=lambda kx: abs(kx[1] - c.x))[0]
                line[key] = c.text if line[key] is None else f"{line[key]} {c.text}"
        else:  # no positions: match by order
            for (key, _), c in zip(cols, row):
                line[key] = c.text
        if not line["description"]:
            continue
        for k in ("quantity", "unit_price", "total_value"):
            line[k] = number(line[k])
        if line["hs_code"]:
            m = re.search(r"\d{4}(?:\.\d{2,4})?", line["hs_code"])
            line["hs_code"] = m.group(0) if m else None
        items.append(line)
    return items
