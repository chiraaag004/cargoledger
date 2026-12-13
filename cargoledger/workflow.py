"""What the web app calls: run the agents, apply reviewer edits, approve and issue, act on the eBL, verify files.

Every human action is written to the shipment's audit trail (edits, review, ledger_log)."""
from __future__ import annotations

import copy
import re
import threading
import time
from pathlib import Path

from cargoledger import services, store
from cargoledger.agents import customs as customs_agent
from cargoledger.agents import quoting as quoting_agent
from cargoledger.agents import risk as risk_agent
from cargoledger.agents.drafter import draw_bol
from cargoledger.agents.extractor import evidence, fields
from cargoledger.agents.validator import validate
from cargoledger.chain.client import PARTIES, LedgerError, shipment_id
from cargoledger.graph import analysis_graph, release_graph
from cargoledger.models import normalise
from cargoledger.state import step
from cargoledger.tools import merkle
from cargoledger.tools.pdf_text import read_pdf

_running: dict[str, threading.Thread] = {}
STATE_KEYS = ("doc", "record", "extraction", "validation", "quote", "customs", "risk", "documents", "anchor", "trace")


class WorkflowError(Exception):
    pass


# ---------------------------------------------------------------- analysis
def start_analysis(sid: str) -> None:
    if sid in _running and _running[sid].is_alive():
        raise WorkflowError("The agents are already working on this shipment.")
    s = store.load(sid)
    s.update(status="analysing", live="extract", error=None, state={}, review=None)
    store.save(s)
    t = threading.Thread(target=_analyse, args=(sid,), daemon=True)
    _running[sid] = t
    t.start()


def _analyse(sid: str):
    data = store.source_bytes(sid)
    s = store.load(sid)
    acc: dict = {"trace": []}
    try:
        inp = {"shipment_id": sid, "source_name": s["source_name"], "source_bytes": data, "trace": []}
        for update in analysis_graph.stream(inp, stream_mode="updates"):
            for node, out in update.items():
                out = out or {}
                acc["trace"] = acc["trace"] + out.get("trace", [])
                acc.update({k: v for k, v in out.items() if k != "trace"})
                s = store.load(sid)
                s["state"] = {k: acc[k] for k in STATE_KEYS if k in acc}
                s["live"] = {"extract": "validate", "validate": "quote · customs", "quote": "risk", "customs": "risk", "risk": None}.get(node)
                store.save(s)
        s = store.load(sid)
        s.update(status="review", live=None)
        store.save(s)
    except Exception as e:  # keep what was done, show the error
        s = store.load(sid)
        s.update(status="failed", live=None, error=f"{type(e).__name__}: {e}")
        store.save(s)


# ---------------------------------------------------------------- review
def _recheck(s: dict, human_fields: set[str]) -> None:
    """Re-run the deterministic agents after a human edit (no model calls)."""
    st = s["state"]
    t0 = time.time()
    rec, entry = customs_agent.assess(st["record"])
    st["record"], st["customs"] = rec, entry
    st["quote"] = quoting_agent.make_quote(rec)
    ev = evidence(rec, (st.get("doc") or {}).get("text", ""))
    for p in human_fields:
        if p in ev and ev[p] is False:
            ev[p] = "human"
    ext = st.get("extraction") or {}
    ext.update(evidence=ev, unverified=[p for p, ok in ev.items() if ok is False],
               cross_check=[d for d in ext.get("cross_check", []) if d["field"] not in human_fields])
    st["extraction"] = ext
    st["validation"] = validate(rec, ext, st.get("doc"))
    others = store.others_with_invoice(s["id"], rec.get("invoice_number"))
    anchor = st.get("anchor") or {}
    st["risk"] = risk_agent.screen(rec, others, own_bill_invoice=anchor.get("invoice") if anchor.get("ok") else None)
    st["trace"] = st.get("trace", []) + step("Validator · Customs · Quoting · Risk", "recheck_after_edit",
                                             f"Re-ran the rule agents on the edited record: {len(st['validation'])} validation finding(s), "
                                             f"risk {st['risk']['level']}", t0)


def update_record(sid: str, record: dict, who: str) -> dict:
    s = store.load(sid)
    if s["status"] in ("analysing", "new"):
        raise WorkflowError("Wait for the agents to finish.")
    old = s["state"].get("record") or {}
    new = normalise(record)
    before, after = dict(fields(old)), dict(fields(new))
    changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
    if len(new.get("goods") or []) != len(old.get("goods") or []):
        changed.append("goods")
    if not changed:
        return s
    now = time.time()
    s["edits"] += [{"at": now, "by": who, "field": p, "old": before.get(p), "new": after.get(p)} for p in changed]
    s["state"]["record"] = new
    human = {e["field"] for e in s["edits"]}
    _recheck(s, human)
    s["state"]["trace"] += step("You", "edit_record", f"{who} changed {len(changed)} field(s): {', '.join(changed[:6])}"
                                + ("…" if len(changed) > 6 else ""), now, kind="human")
    if s["status"] in ("anchored",):
        s["dirty"] = True  # documents on-chain no longer match the record; an amendment is needed
    store.save(s)
    return s


def open_criticals(s: dict) -> list[dict]:
    st = s["state"]
    return [f for f in (st.get("validation") or []) + ((st.get("risk") or {}).get("findings") or []) if f["severity"] == "critical"]


def approve(sid: str, who: str, note: str = "") -> dict:
    s = store.load(sid)
    if s["status"] not in ("review", "blocked"):
        raise WorkflowError(f"Shipment is '{s['status']}', not awaiting review.")
    crit = open_criticals(s)
    if crit and len(note.strip()) < 10:
        raise WorkflowError(f"{len(crit)} critical finding(s) are open. Write an override reason (10+ characters) to release anyway; "
                            "it is recorded in the audit trail.")
    t0 = time.time()
    s["review"] = {"by": who, "at": t0, "note": note.strip(), "overridden": [f["code"] for f in crit]}
    st = s["state"]
    st["trace"] = st.get("trace", []) + step("You", "approve", f"{who} approved the record" +
                                            (f" overriding {len(crit)} critical finding(s): “{note.strip()}”" if crit else ""), t0, kind="human")
    out = release_graph.invoke({"shipment_id": sid, **{k: st[k] for k in STATE_KEYS if k in st}})
    for k in ("documents", "anchor", "trace"):
        st[k] = out.get(k, st.get(k))
    s["status"] = "anchored" if st["anchor"].get("ok") else "blocked"
    s["dirty"] = False
    store.save(s)
    return s


def amend(sid: str, who: str, reason: str) -> dict:
    s = store.load(sid)
    if s["status"] != "anchored":
        raise WorkflowError("Only an issued bill can be amended.")
    if len(reason.strip()) < 5:
        raise WorkflowError("Give a short reason for the amendment; it is written on-chain.")
    st = s["state"]
    t0 = time.time()
    st["trace"] += step("You", "request_amendment", f"{who} asked to re-issue corrected documents: “{reason.strip()}”", t0, kind="human")
    out = release_graph.invoke({"shipment_id": sid, "amend_reason": f"{reason.strip()} ({who})"[:120],
                                **{k: st[k] for k in STATE_KEYS if k in st}})
    st["trace"] = out["trace"]
    if out["anchor"].get("last_error"):
        st["anchor"] = out["anchor"]
        store.save(s)
        raise WorkflowError(out["anchor"]["last_error"])
    st["documents"], st["anchor"] = out["documents"], out["anchor"]
    s["dirty"] = False
    store.save(s)
    return s


# ---------------------------------------------------------------- eBL actions
ACTIONS = {
    "transfer": "Endorse (transfer title)",
    "clear_customs": "Record customs clearance",
    "surrender": "Surrender bill to take delivery",
    "deliver": "Release cargo",
}


def ledger_action(sid: str, action: str, as_role: str, to_role: str | None = None) -> dict:
    s = store.load(sid)
    led = services.ledger()
    if led is None:
        raise WorkflowError(f"Blockchain unavailable: {services.ledger_error()}")
    inv = s["state"]["record"]["invoice_number"]
    if as_role not in PARTIES or (to_role and to_role not in PARTIES):
        raise WorkflowError("Unknown party.")
    entry = {"at": time.time(), "action": action, "label": ACTIONS.get(action, action), "as_role": as_role, "to_role": to_role}
    try:
        if action == "transfer":
            if not to_role:
                raise WorkflowError("Choose who receives the bill.")
            r = led.transfer(inv, as_role, to_role)
        elif action == "clear_customs":
            leaf = next((l["sha256"] for l in s["state"]["anchor"]["leaves"] if l["kind"] == "customs_entry"), s["state"]["anchor"]["root"])
            r = led.clear_customs(inv, leaf, as_role)
        elif action == "surrender":
            r = led.surrender(inv, as_role)
        elif action == "deliver":
            r = led.deliver(inv, as_role)
        else:
            raise WorkflowError(f"Unknown action {action}")
        entry.update(ok=True, tx=r["tx"], block=r["block"], gas=r["gas"])
    except LedgerError as e:
        entry.update(ok=False, error=str(e))
    s["ledger_log"].append(entry)
    st = s["state"]
    who = PARTIES[as_role].name
    st["trace"] = st.get("trace", []) + step(who, action, (f"{entry['label']}" + (f" to {PARTIES[to_role].name}" if to_role else "")
                                                           + (f": tx {entry['tx'][:12]}… block {entry['block']}" if entry["ok"]
                                                              else f": REJECTED by the contract ({entry['error']})")),
                                             entry["at"], kind="chain", status="ok" if entry["ok"] else "bad")
    store.save(s)
    return entry


# ---------------------------------------------------------------- verification
def _find_leaf(file_hash: str):
    for sid in store.all_ids():
        try:
            s = store.load(sid)
        except Exception:
            continue
        anchor = (s.get("state") or {}).get("anchor") or {}
        for h in reversed(anchor.get("history", [])):
            for leaf in h["leaves"]:
                if leaf["sha256"].lower() == file_hash.lower():
                    return s, h, leaf
    return None, None, None


def _lines(data: bytes) -> list[str]:
    try:
        return [l.strip() for l in read_pdf(data).text.splitlines() if l.strip()]
    except Exception:
        return []


def verify_bytes(data: bytes, name: str = "uploaded file") -> dict:
    """Is this exactly a document that was anchored on-chain? The chain is the authority; the local manifest
    only supplies the Merkle proof. Steps are returned so the UI can show the reasoning."""
    led = services.ledger()
    if led is None:
        raise WorkflowError(f"Blockchain unavailable: {services.ledger_error()}")
    h = merkle.sha256_hex(data)
    res = {"name": name, "sha256": h, "bytes": len(data), "steps": [f"SHA-256 of the file: {h}"], "verdict": "unknown"}
    s, ver, leaf = _find_leaf(h)
    if s:
        inv = s["state"]["record"]["invoice_number"]
        res.update(shipment=s["id"], invoice=inv, kind=leaf["kind"], title=leaf["title"], version=ver["version"])
        res["steps"].append(f"Fingerprint is listed in {s['id']}'s manifest as the {leaf['title']} (version {ver['version']}); "
                            f"Merkle proof has {len(leaf['proof'])} sibling hash(es).")
        on_chain = led.verify_document(inv, leaf["sha256"], leaf["proof"])
        res["steps"].append(f"Called TradeLedger.verifyDocument(shipmentId, leaf, proof) on-chain → {on_chain}")
        if leaf["kind"] == "bill_of_lading":
            bol_ok = led.verify_bol(inv, h)
            res["steps"].append(f"Called TradeLedger.verifyBol(shipmentId, sha256) on-chain → {bol_ok}")
            on_chain = on_chain and bol_ok
        bill = led.bill(inv)
        res["bill"] = bill
        if on_chain:
            res["verdict"] = "authentic"
            res["headline"] = f"Authentic: this is the {leaf['title']} for {inv}, exactly as anchored (version {ver['version']})."
            if bill and leaf["kind"] == "bill_of_lading":
                res["headline"] += f" Current holder on-chain: {PARTIES.get(bill['holder_role']).name if bill['holder_role'] in PARTIES else bill['holder']}; status {bill['status']}."
        else:
            res["verdict"] = "superseded"
            res["headline"] = (f"Outdated: this was the {leaf['title']} for {inv} in version {ver['version']}, but the carrier has since "
                               f"amended the bill (on-chain version {bill['version'] if bill else '?'}). Do not rely on it.")
    else:
        res["steps"].append("Fingerprint not found in any shipment manifest.")
        lines = _lines(data)
        m = re.search(r"Invoice\s+(INV-[\w-]+)", "\n".join(lines))
        inv = m.group(1) if m else None
        bill = led.bill(inv) if inv else None
        if bill:
            res.update(invoice=inv, bill=bill, verdict="tampered")
            res["steps"].append(f"The document says it belongs to invoice {inv}; TradeLedger.getBill() has bolHash {bill['bol_hash'][:18]}… "
                                f"which does not equal {h[:18]}…")
            genuine = _genuine_bol(inv)
            if genuine:
                gl = _lines(genuine.read_bytes())
                res["diff"] = [{"genuine": a, "presented": b} for a, b in _pair_lines(gl, lines) if a != b][:12]
            res["headline"] = (f"NOT authentic: it claims to be a document for {inv}, but its fingerprint does not match anything the "
                               "carrier anchored. It has been altered after issue.")
        else:
            res["verdict"] = "unknown"
            res["headline"] = "Unknown: this file was never anchored on the chain, and no issued bill matches it."
    return res


def _pair_lines(a: list[str], b: list[str]):
    import difflib

    sm = difflib.SequenceMatcher(None, a, b)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        for k in range(max(i2 - i1, j2 - j1)):
            yield (a[i1 + k] if i1 + k < i2 else ""), (b[j1 + k] if j1 + k < j2 else "")


def _genuine_bol(invoice: str) -> Path | None:
    for sid in store.all_ids():
        s = store.load(sid)
        st = s.get("state") or {}
        if (st.get("record") or {}).get("invoice_number") == invoice and (st.get("anchor") or {}).get("ok"):
            f = (st.get("documents") or {}).get("bill_of_lading", {}).get("file")
            if f and store.resolve(f).exists():
                return store.resolve(f)
    return None


def log_verification(sid: str | None, res: dict):
    if not sid:
        return
    try:
        s = store.load(sid)
    except KeyError:
        return
    s["verifications"] = (s.get("verifications") or []) + [{"at": time.time(), "name": res["name"], "verdict": res["verdict"], "sha256": res["sha256"]}]
    store.save(s)


TAMPERS = {
    "gross_weight": ("Gross weight raised by 20%", lambda r: r["packing"].__setitem__("gross_weight_kg", round((r["packing"].get("gross_weight_kg") or 0) * 1.2, 1))),
    "consignee": ("Consignee replaced", lambda r: r.__setitem__("consignee", "Sunrise Trade Partners LLC, 401 Biscayne Blvd, Miami, FL, USA")),
    "quantity": ("One extra unit on line 1", lambda r: r["goods"][0].__setitem__("quantity", (r["goods"][0].get("quantity") or 0) + 1)),
}


def tamper(sid: str, kind: str = "gross_weight") -> dict:
    """Make a forged copy of the issued Bill of Lading (same layout, one value changed) and verify it."""
    s = store.load(sid)
    st = s["state"]
    if not (st.get("anchor") or {}).get("ok"):
        raise WorkflowError("Issue the bill first.")
    label, fn = TAMPERS.get(kind, TAMPERS["gross_weight"])
    rec = copy.deepcopy(st["record"])
    fn(rec)
    led = services.ledger()
    ctx = {"shipment_id": "0x" + shipment_id(rec.get("invoice_number") or "").hex(), "contract": led.address, "chain_id": led.w3.eth.chain_id}
    out = store.run_dir(sid) / "tampered"
    out.mkdir(exist_ok=True)
    path = out / f"BillOfLading_{kind}_forged.pdf"
    draw_bol(rec, path, ctx, st["anchor"]["version"])
    res = verify_bytes(path.read_bytes(), path.name)
    res["tamper"] = {"kind": kind, "label": label, "file": f"/api/shipments/{sid}/tampered/{path.name}"}
    log_verification(sid, res)
    return res
