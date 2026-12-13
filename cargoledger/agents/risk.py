"""Risk agent: trade-compliance and fraud screening, including a lookup on the blockchain itself.

The on-chain check is what a shared ledger adds: any party can see that a Bill of Lading already exists for an
invoice, so the same cargo cannot be pledged to two banks (double financing) or released twice."""
from __future__ import annotations

import time

from cargoledger import services
from cargoledger.state import ShipmentState, finding, step
from cargoledger.tools import screening

A = "Risk"
MACHINERY = ("84", "85")
EXEMPT_DENSE = ("8471", "8473", "8517", "8523", "8542", "7113", "9102")  # small, valuable goods


def screen(record: dict, others_with_same_invoice: list[str] | None = None, check_chain: bool = True,
           own_bill_invoice: str | None = None) -> dict:
    """own_bill_invoice: the invoice this shipment itself already issued on-chain (a recheck after issue), so its
    own bill is not reported as a duplicate."""
    f, chain, hits = [], {"checked": False}, set()
    for role, name in (("shipper", record.get("shipper")), ("consignee", record.get("consignee")), ("notify_party", record.get("notify_party"))):
        hit = screening.screen_party(name)
        if hit and hit["name"] not in hits:
            hits.add(hit["name"])
            f.append(finding("critical", "denied_party", f"{role.replace('_', ' ').title()} '{(name or '').split(',')[0]}' matches "
                             f"'{hit['name']}' on the {hit['list']} ({hit['score']:.0%} similar). Release must be blocked.",
                             field=role, agent=A))
    for i, g in enumerate(record.get("goods") or []):
        c = screening.controlled_goods(g.get("hs_code"))
        if c:
            sev = "critical" if c["prefix"] in ("93", "2844") else "warning"
            f.append(finding(sev, "controlled_goods", f"Line {i + 1} ({g.get('description')}, HS {g.get('hs_code')}): {c['category']}. {c['reason']}.",
                             field=f"goods.{i}.hs_code", agent=A))
    gross = (record.get("packing") or {}).get("gross_weight_kg")
    goods = record.get("goods") or []
    value = sum(g.get("total_value") or 0 for g in goods)
    if gross and value:
        machinery = [g for g in goods if str(g.get("hs_code") or "")[:2] in MACHINERY and not str(g.get("hs_code") or "").replace(".", "")[:4] in EXEMPT_DENSE]
        density = value / gross
        if machinery and density > 1500:
            f.append(finding("warning", "implausible_weight", f"Declared gross weight {gross:,.1f} kg for {value:,.0f} of machinery "
                             f"({density:,.0f} per kg). Industrial machinery is usually far heavier: check the weight, it drives freight and the B/L.",
                             field="packing.gross_weight_kg", agent=A))
        if density < 0.2:
            f.append(finding("warning", "undervaluation", f"Value density {density:.2f} per kg is unusually low: possible under-invoicing.",
                             field="total_invoice_value", agent=A))
    declared = record.get("total_invoice_value")
    if declared and value and declared < value * 0.95:
        f.append(finding("warning", "under_declared", f"Declared total {declared:,.2f} is {1 - declared / value:.0%} below the sum of the lines "
                         f"({value:,.2f}): a classic under-invoicing pattern to reduce duty.", field="total_invoice_value", agent=A))
    inv = record.get("invoice_number")
    if others_with_same_invoice:
        f.append(finding("warning", "duplicate_local", f"Invoice {inv} was also uploaded as shipment(s) {', '.join(others_with_same_invoice)}.",
                         field="invoice_number", agent=A))
    if check_chain and inv:
        led = services.ledger()
        if led is None:
            chain = {"checked": False, "error": services.ledger_error()}
        else:
            bill = led.bill(inv)
            own = bool(bill) and own_bill_invoice is not None and " ".join(own_bill_invoice.upper().split()) == " ".join(inv.upper().split())
            chain = {"checked": True, "exists": bool(bill), "bill": bill, "own": own}
            if bill and not own:
                f.append(finding("critical", "already_on_chain", f"A Bill of Lading for {inv} is already on the blockchain (status {bill['status']}, "
                                 f"held by the {bill['holder_role']}). Issuing a second one would let the same cargo be financed or "
                                 f"claimed twice; the smart contract will refuse it.", field="invoice_number", agent=A))
    crit = sum(1 for x in f if x["severity"] == "critical")
    warn = sum(1 for x in f if x["severity"] == "warning")
    level = "HIGH" if crit else ("MEDIUM" if warn else "LOW")
    return {"level": level, "findings": f, "chain": chain}


def risk_node(state: ShipmentState) -> dict:
    t0 = time.time()
    from cargoledger import store

    others = store.others_with_invoice(state.get("shipment_id"), state["record"].get("invoice_number"))
    r = screen(state["record"], others)
    chain_txt = ("on-chain duplicate check: " + ("bill already exists" if r["chain"].get("exists") else "no existing bill")) \
        if r["chain"].get("checked") else "chain not reachable"
    summary = f"Risk {r['level']}: {len(r['findings'])} finding(s); {chain_txt}"
    return {"risk": r, "trace": step(A, "screen_shipment", summary, t0, kind="chain" if r["chain"].get("checked") else "rule",
                                     status={"HIGH": "bad", "MEDIUM": "warn"}.get(r["level"], "ok"), details=r["findings"])}
