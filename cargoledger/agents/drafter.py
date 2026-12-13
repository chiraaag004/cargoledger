"""Drafter agent: draws the Bill of Lading, freight quotation and customs entry as PDFs.

PDFs are written with ReportLab's invariant mode (no creation timestamp or random ID inside the file), so the
same approved data always produces byte-identical files and therefore the same SHA-256 fingerprint."""
from __future__ import annotations

import time
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

from cargoledger import store
from cargoledger.state import ShipmentState, step

INK = colors.HexColor("#1d2733")
BAND = colors.HexColor("#1f3a5f")
SOFT = colors.HexColor("#eef2f6")
LINE = colors.HexColor("#b8c2cc")
W, H = A4


def _s(v, default="—") -> str:
    return default if v in (None, "") else str(v)


def _num(v, nd=2) -> str:
    return "—" if v is None else f"{v:,.{nd}f}"


def _canvas(path: Path, title: str, subtitle: str, brand=("OCEANIC LINES", "CargoLedger demo carrier")) -> canvas.Canvas:
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle(title)
    c.setFillColor(BAND)
    c.rect(0, H - 64, W, 64, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(36, H - 34, title)
    c.setFont("Helvetica", 9)
    c.drawString(36, H - 50, subtitle)
    c.setFont("Helvetica-Bold", 10)
    c.drawRightString(W - 36, H - 34, brand[0])
    c.setFont("Helvetica", 8)
    c.drawRightString(W - 36, H - 48, brand[1])
    c.setFillColor(INK)
    return c


def _box(c, x, y, w, h, label, value, size=9.5):
    """A labelled box; y is the top edge. Long values wrap."""
    c.setStrokeColor(LINE)
    c.rect(x, y - h, w, h, stroke=1, fill=0)
    c.setFont("Helvetica-Bold", 7)
    c.setFillColor(colors.HexColor("#5b6876"))
    c.drawString(x + 5, y - 10, label.upper())
    c.setFillColor(INK)
    c.setFont("Helvetica", size)
    yy = y - 23
    for chunk in str(value).split("\n"):
        for line in simpleSplit(chunk, "Helvetica", size, w - 10):
            if yy < y - h + 4:
                return
            c.drawString(x + 5, yy, line)
            yy -= size + 2.5


def _table(c, x, y, cols, rows, widths, size=8.8, row_h=15, align=None):
    align = align or ["l"] * len(cols)
    total_w = sum(widths)
    c.setFillColor(SOFT)
    c.rect(x, y - row_h, total_w, row_h, fill=1, stroke=0)
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", size)

    def put(vals, yy, font):
        c.setFont(font, size)
        xx = x
        for v, wdt, a in zip(vals, widths, align):
            txt = simpleSplit(str(v), font, size, wdt - 8)[:1]
            txt = txt[0] if txt else ""
            if a == "r":
                c.drawRightString(xx + wdt - 4, yy, txt)
            else:
                c.drawString(xx + 4, yy, txt)
            xx += wdt

    put(cols, y - row_h + 4.5, "Helvetica-Bold")
    yy = y - row_h
    for r in rows:
        yy -= row_h
        put(r, yy + 4.5, "Helvetica")
        c.setStrokeColor(colors.HexColor("#dde3ea"))
        c.line(x, yy, x + total_w, yy)
    return yy


def _footer(c, text):
    c.setFont("Helvetica", 7.5)
    c.setFillColor(colors.HexColor("#5b6876"))
    y = 46
    for line in simpleSplit(text, "Helvetica", 7.5, W - 72):
        c.drawString(36, y, line)
        y -= 10
    c.setFillColor(INK)


def bl_number(record: dict) -> str:
    inv = "".join(ch for ch in _s(record.get("invoice_number"), "0000") if ch.isalnum())
    return f"OLN{inv[-8:].upper()}"


def draw_bol(rec: dict, path: Path, chain: dict, version: int):
    r, p = rec.get("routing") or {}, rec.get("packing") or {}
    c = _canvas(path, "BILL OF LADING", "Electronic negotiable Bill of Lading (eBL) for port-to-port or combined transport")
    top = H - 80
    half = (W - 72) / 2
    _box(c, 36, top, half, 62, "Shipper", _s(rec.get("shipper")))
    _box(c, 36 + half, top, half, 62, "B/L number · shipment ID",
         f"{bl_number(rec)}   (version {version})\nInvoice {_s(rec.get('invoice_number'))}\nID {chain.get('shipment_id', '')[:34]}…", size=8.6)
    _box(c, 36, top - 62, half, 62, "Consignee", _s(rec.get("consignee")))
    _box(c, 36 + half, top - 62, half, 62, "Title control",
         f"Held and transferred on TradeLedger\ncontract {chain.get('contract', 'pending')[:22]}…\nchain id {chain.get('chain_id', '—')}", size=8.6)
    _box(c, 36, top - 124, half, 40, "Notify party", _s(rec.get("notify_party")))
    _box(c, 36 + half, top - 124, half, 40, "Vessel / voyage", _s(r.get("vessel")))
    q = (W - 72) / 4
    for i, (lab, val) in enumerate((("Place of receipt", r.get("place_of_receipt")), ("Port of loading", r.get("pol")),
                                     ("Port of discharge", r.get("pod")), ("Place of delivery", r.get("place_of_delivery")))):
        _box(c, 36 + i * q, top - 164, q, 36, lab, _s(val))
    y = top - 226
    c.setFont("Helvetica-Bold", 9)
    c.drawString(36, y + 8, "PARTICULARS FURNISHED BY THE SHIPPER")
    rows = []
    for i, g in enumerate(rec.get("goods") or []):
        rows.append([_s(p.get("marks")) if i == 0 else "", f"{p.get('package_count') or ''} {p.get('package_type') or ''}" if i == 0 else "",
                     f"{_s(g.get('description'))}  (HS {_s(g.get('hs_code'))})", _num(g.get("quantity"), 0)])
    y = _table(c, 36, y, ["Marks & numbers", "Packages", "Description of goods", "Qty"], rows, [110, 90, 255, 68], align=["l", "l", "l", "r"])
    y -= 26
    third = (W - 72) / 3
    _box(c, 36, y, third, 36, "Gross weight", f"{_num(p.get('gross_weight_kg'), 1)} kg")
    _box(c, 36 + third, y, third, 36, "Measurement", f"{_num(p.get('volume_cbm'), 2)} m³")
    _box(c, 36 + 2 * third, y, third, 36, "Equipment · freight", f"{_s(r.get('container_type'))} · {_s(r.get('freight_terms'))}")
    y -= 52
    _box(c, 36, y, W - 72, 64, "Shipped on board, apparent good order and condition",
         "One (1) original electronic Bill of Lading. Title to the goods passes only by transfer of this bill on the TradeLedger "
         "contract: the current holder recorded on-chain is the party entitled to the goods. Before accepting or paying "
         "against this document, check its SHA-256 fingerprint and current holder on the chain.", size=8.5)
    c.setFont("Helvetica", 9)
    c.drawString(36, y - 84, f"Place of issue: {_s(r.get('pol'))}    Invoice date: {_s(rec.get('invoice_date'))}    "
                             "Issued for the carrier: Oceanic Lines")
    _footer(c, "Demo document generated by CargoLedger. Parties and carrier are fictional. The PDF is produced deterministically: "
               "the same approved data yields the same file and the same fingerprint.")
    c.save()


def draw_quote(rec: dict, q: dict, path: Path):
    c = _canvas(path, "FREIGHT QUOTATION", f"Invoice {_s(rec.get('invoice_number'))} · valid {q.get('validity_days', 30)} days")
    top = H - 84
    half = (W - 72) / 2
    _box(c, 36, top, half, 44, "Route", f"{q['pol']} → {q['pod']}   ({q['mode']})")
    _box(c, 36 + half, top, half, 44, "Basis · transit", f"{q['basis']} · {q['transit_days']} days")
    _box(c, 36, top - 44, W - 72, 44, "Customer", _s(rec.get("shipper")))
    y = top - 112
    rows = [[l["label"], f"{l['amount']:,.2f} {q['currency']}"] for l in q["lines"]]
    y = _table(c, 36, y, ["Charge", "Amount"], rows, [380, 143], align=["l", "r"])
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(W - 40, y - 20, f"Total: {q['total']:,.2f} {q['currency']}")
    _footer(c, "Rates from the CargoLedger demo rate sheet (data/rates.csv). Subject to space and equipment availability.")
    c.save()


def draw_customs(rec: dict, entry: dict, path: Path):
    c = _canvas(path, "CUSTOMS ENTRY (DUTY ESTIMATE)", f"Entry {entry['entry_number']} · invoice {_s(rec.get('invoice_number'))}",
                brand=("IMPORT DECLARATION", "prepared for the customs broker"))
    top = H - 84
    half = (W - 72) / 2
    _box(c, 36, top, half, 50, "Importer", _s(rec.get("consignee")))
    _box(c, 36 + half, top, half, 50, "Port of entry · incoterms", f"{_s((rec.get('routing') or {}).get('pod'))} · {_s(rec.get('incoterms'))}")
    y = top - 72
    cur = entry["currency"]
    rows = [[l["hs_code"] or "—", l["description"], f"{l['value']:,.2f}", "—" if l["duty_rate"] is None else f"{l['duty_rate']:.1%}",
             f"{l['duty']:,.2f}"] for l in entry["lines"]]
    y = _table(c, 36, y, ["HS code", "Description", f"Value {cur}", "Rate", f"Duty {cur}"], rows, [62, 233, 86, 52, 90],
               align=["l", "l", "r", "r", "r"])
    c.setFont("Helvetica-Bold", 11)
    c.drawRightString(W - 40, y - 20, f"Total duty: {entry['total_duty']:,.2f} {cur}   (effective {entry['effective_rate']:.1%})")
    c.setFont("Helvetica", 8.5)
    yy = y - 44
    for l in entry["lines"]:
        if l["origin"] != "invoice":
            c.drawString(40, yy, f"Line {l['line'] + 1}: HS {l['hs_code']} assigned by the customs agent ({l['origin']}; confidence {l['confidence']:.0%})."[:120])
            yy -= 12
    _footer(c, entry["note"])
    c.save()


def draft(state: dict, out_dir: Path, version: int, chain_ctx: dict) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    rec, inv = state["record"], state["record"].get("invoice_number") or "DRAFT"
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in inv)
    docs = {}
    p = out_dir / f"BillOfLading_{safe}.pdf"
    draw_bol(rec, p, chain_ctx, version)
    docs["bill_of_lading"] = {"file": store.rel(p), "title": "Bill of Lading"}
    if (state.get("quote") or {}).get("ok"):
        p = out_dir / f"FreightQuote_{safe}.pdf"
        draw_quote(rec, state["quote"], p)
        docs["freight_quote"] = {"file": store.rel(p), "title": "Freight quotation"}
    if state.get("customs"):
        p = out_dir / f"CustomsEntry_{safe}.pdf"
        draw_customs(rec, state["customs"], p)
        docs["customs_entry"] = {"file": store.rel(p), "title": "Customs entry"}
    return docs


def drafter_node(state: ShipmentState) -> dict:
    from cargoledger import services
    from cargoledger.chain.client import shipment_id

    t0 = time.time()
    version = (state.get("anchor") or {}).get("version", 0) + 1
    led = services.ledger()
    ctx = {"shipment_id": "0x" + shipment_id(state["record"].get("invoice_number") or "").hex(),
           "contract": led.address if led else "unavailable", "chain_id": led.w3.eth.chain_id if led else "—"}
    docs = draft(state, store.run_dir(state["shipment_id"]) / "docs" / f"v{version}", version, ctx)
    return {"documents": docs, "trace": step("Drafter", "draw_documents", f"Drew {len(docs)} PDF(s) for version {version}: "
                                             + ", ".join(d["title"] for d in docs.values()), t0)}
