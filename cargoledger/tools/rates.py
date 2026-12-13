"""Freight quoting from data/rates.csv with port-name normalisation and container / chargeable-weight logic."""
from __future__ import annotations

import csv
import math
import re
from functools import lru_cache

from cargoledger import config

CAPACITY_CBM = {"20GP": 28.0, "40GP": 58.0, "40HC": 68.0}
AIR_VOLUMETRIC_KG_PER_CBM = 167.0


@lru_cache(maxsize=1)
def _rates() -> list[dict]:
    with open(config.DATA_DIR / "rates.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@lru_cache(maxsize=1)
def _aliases() -> dict[str, str]:
    with open(config.DATA_DIR / "port_aliases.csv", newline="", encoding="utf-8") as f:
        return {r["alias"].strip().lower(): r["port"] for r in csv.DictReader(f)}


def canonical_port(name: str | None) -> str | None:
    if not name:
        return None
    raw = str(name).strip()
    key = raw.lower()
    if key in _aliases():
        return _aliases()[key]
    key = re.split(r"[,(]", key)[0].strip()
    if key in _aliases():
        return _aliases()[key]
    known = {r["origin_port"] for r in _rates()} | {r["dest_port"] for r in _rates()}
    for k in known:
        if k.lower() == key or k.lower() in key:
            return k
    return raw.title()


def containers(container_text: str | None, cbm: float | None) -> tuple[int, str]:
    """'2 x 40HC' -> (2, '40HC'). Without a declaration, pick the smallest box that fits the volume."""
    if container_text:
        m = re.search(r"(\d+)\s*[x×]\s*(20GP|40GP|40HC|20|40)", container_text.upper().replace(" ", " "))
        if m:
            kind = {"20": "20GP", "40": "40GP"}.get(m.group(2), m.group(2))
            return int(m.group(1)), kind
        for kind in ("40HC", "40GP", "20GP"):
            if kind in container_text.upper():
                return 1, kind
    if cbm:
        for kind in ("20GP", "40HC"):
            if cbm <= CAPACITY_CBM[kind]:
                return 1, kind
        return math.ceil(cbm / CAPACITY_CBM["40HC"]), "40HC"
    return 1, "40HC"


def quote(pol: str | None, pod: str | None, container_text: str | None = None, cbm: float | None = None,
          gross_kg: float | None = None) -> dict:
    a, b = canonical_port(pol), canonical_port(pod)
    if not a or not b:
        return {"ok": False, "error": "Port of loading or discharge missing", "pol": a, "pod": b}
    lane = next((r for r in _rates() if r["origin_port"].lower() == a.lower() and r["dest_port"].lower() == b.lower()), None)
    if not lane:
        lanes = sorted({f"{r['origin_port']} → {r['dest_port']}" for r in _rates()})
        return {"ok": False, "error": f"No rate on file for {a} → {b}", "pol": a, "pod": b, "known_lanes": lanes}
    base, baf, thc, minimum = (float(lane[k]) for k in ("base_rate", "surcharge_baf", "surcharge_thc", "min_freight"))
    lines = []
    if lane["rate_basis"] == "per_container":
        n, kind = containers(container_text, cbm)
        freight = base * n * (1.15 if kind == "40HC" else 1.0)
        lines += [(f"Ocean freight {n} × {kind}" + (" (+15% high-cube)" if kind == "40HC" else ""), freight),
                  (f"Bunker adjustment (BAF) {n} × {baf:,.0f}", baf * n), (f"Terminal handling (THC) {n} × {thc:,.0f}", thc * n)]
        basis = f"{n} × {kind}"
    else:
        chargeable = max(gross_kg or 0, (cbm or 0) * AIR_VOLUMETRIC_KG_PER_CBM)
        freight = base * chargeable
        lines += [(f"Air freight {chargeable:,.0f} kg chargeable × {base}", freight),
                  (f"Fuel surcharge {chargeable:,.0f} kg × {baf}", baf * chargeable), ("Terminal handling", thc)]
        basis = f"{chargeable:,.0f} kg chargeable"
    subtotal = sum(v for _, v in lines)
    if subtotal < minimum:
        lines.append(("Minimum freight adjustment", minimum - subtotal))
    total = round(sum(v for _, v in lines), 2)
    return {"ok": True, "pol": a, "pod": b, "mode": lane["mode"], "basis": basis, "currency": lane["currency"],
            "lines": [{"label": l, "amount": round(v, 2)} for l, v in lines], "total": total,
            "transit_days": int(lane["transit_days"]), "validity_days": 30}
