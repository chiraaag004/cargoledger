"""Generate the demo invoices in samples/ (commercial invoice + packing list on one page).

    python scripts/make_samples.py

Each sample exercises a different path through the agents and the chain. Company names are fictional."""
from __future__ import annotations

import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples"

SAMPLES = [
    {
        "file": "01_Clean_Robots_INV-24017.pdf",
        "invoice": "INV-24017", "date": "2026-11-28", "incoterms": "FOB Shanghai", "currency": "USD",
        "shipper": ["Huaxin Automation Co., Ltd", "88 Zhangjiang Road, Shanghai, China"],
        "consignee": ["Pacific Assembly Systems Inc", "1200 Harbor Blvd, Long Beach, CA, USA"],
        "notify": ["Same as consignee"],
        "pol": "Shanghai", "pod": "Los Angeles", "receipt": "Shanghai CY", "delivery": "Long Beach, CA",
        "vessel": "MV Pacific Meridian V.112E", "container": "1 x 40HC", "freight": "Freight Prepaid",
        "items": [("Industrial robot arm, 6-axis", "8479.50", "China", 4, 18500.00),
                  ("Robot controller cabinet", "8537.10", "China", 4, 3200.00),
                  ("Cable harness set", "8544.42", "China", 40, 85.00)],
        "packages": "8 Wooden Crates", "gross": "4,860", "net": "4,120", "cbm": "21.6", "marks": "HXA/PAS/LB 01-08",
    },
    {
        "file": "02_HighDuty_Textiles_INV-24018.pdf",
        "invoice": "INV-24018", "date": "2026-11-30", "incoterms": "CIF Felixstowe", "currency": "USD",
        "shipper": ["Tirupur Knit Works Pvt Ltd", "14 Avinashi Road, Tirupur, Tamil Nadu, India"],
        "consignee": ["Harbourline Retail Ltd", "22 Dock Street, Ipswich, United Kingdom"],
        "notify": ["Harbourline Retail Ltd, Ipswich"],
        "pol": "Chennai", "pod": "Felixstowe", "receipt": "Tirupur ICD", "delivery": "Ipswich DC",
        "vessel": "MV Coromandel Star V.044W", "container": "1 x 40HC", "freight": "Freight Prepaid",
        "items": [("Cotton T-shirts, knitted", "6109.10", "India", 12000, 3.20),
                  ("Men's cotton shirts", "6205.20", "India", 4000, 6.75),
                  ("Terry cotton towels", "6302.60", "India", 3000, 2.10)],
        "packages": "640 Cartons", "gross": "7,950", "net": "7,200", "cbm": "58.4", "marks": "HRL/IPS/1-640",
    },
    {
        "file": "03_MissingHS_Appliances_INV-24019.pdf",
        "invoice": "INV-24019", "date": "2026-12-02", "incoterms": "CIF Nhava Sheva", "currency": "EUR",
        "shipper": ["Rheinwerk Haushaltsgeraete GmbH", "Speicherstadt 5, Hamburg, Germany"],
        "consignee": ["Deccan Home Appliances Ltd", "Plot 7, MIDC Andheri East, Mumbai, India"],
        "notify": ["Deccan Home Appliances Ltd, Mumbai"],
        "pol": "Hamburg", "pod": "Nhava Sheva", "receipt": "Hamburg CTA", "delivery": "Bhiwandi warehouse",
        "vessel": "MV Elbe Express V.231S", "container": "1 x 20GP", "freight": "Freight Prepaid",
        "items": [("Espresso coffee machines", "", "Germany", 150, 420.00),
                  ("Stainless steel cookware sets", "", "Germany", 600, 38.00),
                  ("LED lamps 9W", "", "Germany", 5000, 1.10),
                  ("Centrifugal water pumps", "", "Germany", 80, 260.00)],
        "packages": "210 Cartons", "gross": "6,350", "net": "5,900", "cbm": "24.8", "marks": "DHA/BOM/1-210",
    },
    {
        "file": "04_RedFlags_INV-24020.pdf",
        "invoice": "INV-24020", "date": "2026-12-04", "incoterms": "CFR Jebel Ali", "currency": "USD",
        "shipper": ["Meridian Tech Supplies Pte Ltd", "3 Tuas Avenue 8, Singapore"],
        "consignee": ["Northwind Vector Trading FZE", "Jebel Ali Free Zone, Dubai, UAE"],
        "notify": ["Northwind Vector Trading FZE"],
        "pol": "Singapore", "pod": "Jebel Ali", "receipt": "Singapore", "delivery": "Jebel Ali Free Zone",
        "vessel": "MV Straits Horizon V.019W", "container": "1 x 40HC", "freight": "Freight Prepaid",
        "items": [("5-axis CNC machining centre", "8457.10", "Germany", 2, 245000.00),
                  ("Marine radar apparatus", "8526.10", "Japan", 6, 18000.00),
                  ("Computer spare parts", "8473.30", "Singapore", 1, 1200.00)],
        "total_override": "520,000.00",
        "packages": "4 Wooden Crates", "gross": "1,950", "net": "2,300", "cbm": "48.0", "marks": "NVT/JEA/1-4",
    },
    {
        "file": "05_Duplicate_INV-24017.pdf",
        "invoice": "INV-24017", "date": "2026-12-06", "incoterms": "FOB Shanghai", "currency": "USD",
        "shipper": ["Huaxin Automation Co., Ltd", "88 Zhangjiang Road, Shanghai, China"],
        "consignee": ["Sunrise Trade Partners LLC", "401 Biscayne Blvd, Miami, FL, USA"],
        "notify": ["Same as consignee"],
        "pol": "Shanghai", "pod": "Los Angeles", "receipt": "Shanghai CY", "delivery": "Long Beach, CA",
        "vessel": "MV Pacific Meridian V.112E", "container": "1 x 40HC", "freight": "Freight Prepaid",
        "items": [("Industrial robot arm, 6-axis", "8479.50", "China", 4, 18500.00),
                  ("Robot controller cabinet", "8537.10", "China", 4, 3200.00),
                  ("Cable harness set", "8544.42", "China", 40, 85.00)],
        "packages": "8 Wooden Crates", "gross": "4,860", "net": "4,120", "cbm": "21.6", "marks": "HXA/PAS/LB 01-08",
    },
]


def money(v: float) -> str:
    return f"{v:,.2f}"


def draw(s: dict, path: Path):
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    w, h = A4
    c.setFillColor(colors.HexColor("#1f3a5f"))
    c.rect(0, h - 70, w, 70, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 17)
    c.drawString(40, h - 42, "COMMERCIAL INVOICE & PACKING LIST")
    c.setFillColor(colors.black)
    y = h - 100
    c.setFont("Helvetica", 10)
    c.drawString(40, y, f"Invoice No: {s['invoice']}")
    c.drawString(230, y, f"Date: {s['date']}")
    c.drawString(380, y, f"Currency: {s['currency']}")
    y -= 16
    c.drawString(40, y, f"Incoterms: {s['incoterms']}")
    y -= 30
    for x, label, lines in ((40, "SHIPPER / EXPORTER:", s["shipper"]), (310, "CONSIGNEE / IMPORTER:", s["consignee"])):
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(x, y, label)
        c.setFont("Helvetica", 10)
        for k, line in enumerate(lines):
            c.drawString(x, y - 14 * (k + 1), line)
    y -= 58
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(40, y, "NOTIFY PARTY:")
    c.setFont("Helvetica", 10)
    c.drawString(40, y - 14, s["notify"][0])
    y -= 44
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(40, y, "ROUTING DETAILS")
    c.setFont("Helvetica", 10)
    y -= 15
    c.drawString(40, y, f"Port of Loading: {s['pol']}")
    c.drawString(310, y, f"Port of Discharge: {s['pod']}")
    y -= 14
    c.drawString(40, y, f"Place of Receipt: {s['receipt']}")
    c.drawString(310, y, f"Place of Delivery: {s['delivery']}")
    y -= 14
    c.drawString(40, y, f"Vessel / Voyage: {s['vessel']}")
    c.drawString(310, y, f"Container: {s['container']}")
    y -= 14
    c.drawString(40, y, f"Freight Terms: {s['freight']}")
    y -= 32
    cols = [(40, "Description of Goods"), (240, "HS Code"), (300, "Origin"), (365, "Qty"), (420, "Unit Price"), (490, "Amount")]
    c.setFillColor(colors.HexColor("#e8edf3"))
    c.rect(36, y - 5, w - 72, 17, fill=1, stroke=0)
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 9.5)
    for x, t in cols:
        c.drawString(x, y, t)
    c.setFont("Helvetica", 10)
    total = 0.0
    for desc, hs, origin, qty, price in s["items"]:
        y -= 17
        amount = qty * price
        total += amount
        for (x, _), t in zip(cols, (desc, hs, origin, f"{qty:,}", money(price), money(amount))):
            if t:
                c.drawString(x, y, t)
    y -= 10
    c.line(36, y, w - 36, y)
    y -= 18
    c.setFont("Helvetica-Bold", 10.5)
    c.drawString(40, y, f"Total Invoice Value: {s['currency']} {s.get('total_override') or money(total)}")
    y -= 34
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(40, y, "PACKING DETAILS")
    c.setFont("Helvetica", 10)
    y -= 15
    c.drawString(40, y, f"Total Packages: {s['packages']}")
    c.drawString(230, y, f"Gross Weight: {s['gross']} kg")
    c.drawString(400, y, f"Net Weight: {s['net']} kg")
    y -= 14
    c.drawString(40, y, f"Volume: {s['cbm']} CBM")
    c.drawString(230, y, f"Marks: {s['marks']}")
    y -= 44
    c.setFont("Helvetica-Oblique", 8.5)
    c.setFillColor(colors.HexColor("#555555"))
    c.drawString(40, y, "Declaration: we certify that this invoice shows the actual price of the goods described and that all particulars are true and correct.")
    c.drawString(40, 40, "Demo document generated for CargoLedger. All companies are fictional.")
    c.save()


def main():
    OUT.mkdir(exist_ok=True)
    for s in SAMPLES:
        draw(s, OUT / s["file"])
        print("wrote", OUT / s["file"])


if __name__ == "__main__":
    sys.exit(main())
