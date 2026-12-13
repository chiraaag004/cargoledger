"""Notary agent: fingerprints the approved documents and commits them to the blockchain.

1. SHA-256 of every generated PDF plus the canonical JSON of the approved data record (the leaves).
2. A Merkle tree over the leaves; its root commits the whole bundle in 32 bytes.
3. The carrier's wallet calls TradeLedger.issue(shipmentId, invoice, bolHash, bundleRoot, shipper, consignee),
   or amend(...) for a corrected version. The contract, not this code, decides whether that is allowed."""
from __future__ import annotations

import time
from pathlib import Path

from cargoledger import services, store
from cargoledger.chain.client import LedgerError, shipment_id
from cargoledger.state import ShipmentState, step
from cargoledger.tools import merkle

ORDER = ["bill_of_lading", "freight_quote", "customs_entry", "data_record"]


def fingerprint(documents: dict, record: dict) -> list[dict]:
    leaves = []
    for kind in ORDER:
        if kind == "data_record":
            leaves.append({"kind": kind, "title": "Approved data record (JSON)", "sha256": merkle.sha256_hex(merkle.canonical_json(record)), "file": None})
        elif kind in documents:
            data = store.resolve(documents[kind]["file"]).read_bytes()
            leaves.append({"kind": kind, "title": documents[kind]["title"], "sha256": merkle.sha256_hex(data),
                           "file": documents[kind]["file"], "bytes": len(data)})
    return leaves


def notarize(state: dict, reason: str = "") -> dict:
    """Returns the anchor record (always), with ok=False and the contract's reason when the chain refuses."""
    rec = state["record"]
    inv = rec.get("invoice_number") or ""
    prev = state.get("anchor") or {}
    version = prev.get("version", 0) + 1
    leaves = fingerprint(state["documents"], rec)
    tree = merkle.build([l["sha256"] for l in leaves])
    for i, l in enumerate(leaves):
        l["proof"] = merkle.proof(tree["levels"], i)
    anchor = {"version": version, "invoice": inv, "shipment_id": "0x" + shipment_id(inv).hex(), "leaves": leaves,
              "root": tree["root"], "levels": tree["levels"], "bol_hash": leaves[0]["sha256"],
              "history": prev.get("history", []), "ok": False}
    led = services.ledger()
    if led is None:
        anchor["error"] = f"Blockchain unavailable: {services.ledger_error()}"
        return anchor
    try:
        if prev.get("ok"):
            tx = led.amend(inv, anchor["bol_hash"], anchor["root"], reason or "corrected documents")
            anchor["action"] = "amend"
        else:
            tx = led.issue(inv, anchor["bol_hash"], anchor["root"])
            anchor["action"] = "issue"
        anchor.update({"ok": True, "tx": tx["tx"], "block": tx["block"], "gas": tx["gas"], "events": tx["events"],
                       "contract": led.address, "chain_id": led.w3.eth.chain_id, "at": time.time()})
    except LedgerError as e:
        anchor.update({"error": str(e), "action": "amend" if prev.get("ok") else "issue"})
        if prev.get("ok"):  # a refused amendment leaves the previous anchor in force
            keep = {k: v for k, v in prev.items() if k != "history"}
            anchor = {**keep, "history": prev.get("history", []), "last_error": f"Amendment refused by the contract: {e}"}
            return anchor
    if anchor["ok"]:
        anchor["history"] = prev.get("history", []) + [{"version": version, "root": anchor["root"], "bol_hash": anchor["bol_hash"],
                                                       "tx": anchor["tx"], "block": anchor["block"], "action": anchor["action"],
                                                       "leaves": [{k: l[k] for k in ("kind", "title", "sha256", "proof", "file")} for l in leaves]}]
    return anchor


def notary_node(state: ShipmentState) -> dict:
    t0 = time.time()
    anchor = notarize(state, state.get("amend_reason", ""))
    if anchor.get("ok") and anchor.get("version") == (state.get("anchor") or {}).get("version", 0) + 1:
        summary = (f"{anchor['action']}: {len(anchor['leaves'])} fingerprints, Merkle root {anchor['root'][:12]}…; "
                   f"tx {anchor['tx'][:12]}… in block {anchor['block']} ({anchor['gas']:,} gas)")
        status = "ok"
    else:
        summary = "Refused by the smart contract: " + (anchor.get("error") or anchor.get("last_error") or "unknown")
        status = "bad"
    return {"anchor": anchor, "trace": step("Notary", "anchor_on_chain", summary, t0, kind="chain", status=status,
                                            details={"root": anchor.get("root"), "tx": anchor.get("tx")})}
