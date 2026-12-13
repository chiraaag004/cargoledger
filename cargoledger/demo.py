"""Saved demo runs for presenting: build them once (offline, no AI calls), restore them any time.

    python scripts/build_demo.py            build runs/ + chain_data/ and save demo/demo_snapshot.zip
    python scripts/build_demo.py --restore  put the saved snapshot back (also a button in the app's Chain view)

The snapshot holds the shipments (runs/) and the chain's journal (chain_data/). On start the app replays the
journal, so the restored chain has the same contract address, blocks and transaction hashes as when it was built."""
from __future__ import annotations

import shutil
import time
import zipfile
from pathlib import Path

from cargoledger import config, services, store, workflow

SNAPSHOT = config.ROOT / "demo" / "demo_snapshot.zip"
WHO = "User"


def _run(sample: str) -> str:
    sid = store.create(sample, (config.SAMPLES_DIR / sample).read_bytes())
    workflow.start_analysis(sid)
    for _ in range(600):
        if store.load(sid)["status"] != "analysing":
            break
        time.sleep(0.05)
    s = store.load(sid)
    if s["status"] != "review":
        raise RuntimeError(f"{sample}: agents ended in '{s['status']}': {s.get('error')}")
    return sid


def _act(sid: str, action: str, as_role: str, to_role: str | None = None, expect_ok: bool = True):
    e = workflow.ledger_action(sid, action, as_role, to_role)
    if e["ok"] != expect_ok:
        raise RuntimeError(f"{sid} {action} as {as_role}: expected ok={expect_ok}, got {e}")
    return e


def build(log=print) -> list[str]:
    if config.llm_enabled():
        raise RuntimeError("Set LLM_MODE=offline (build_demo.py does this) so the saved runs need no AI calls.")
    store.wipe_all()
    services.reset_ledger(wipe=not config.CHAIN_RPC_URL)
    if services.ledger() is None:
        raise RuntimeError(f"chain unavailable: {services.ledger_error()}")
    lines = []

    # SH-001: the full life of a bill, with refused attempts and a forged copy.
    a = _run("01_Clean_Robots_INV-24017.pdf")
    workflow.approve(a, WHO)
    _act(a, "deliver", "bank", expect_ok=False)                 # only the issuing carrier
    _act(a, "transfer", "shipper", "bank")
    _act(a, "transfer", "bank", "consignee")
    _act(a, "deliver", "carrier", expect_ok=False)              # bill not surrendered
    _act(a, "surrender", "consignee")
    _act(a, "deliver", "carrier", expect_ok=False)              # customs not cleared
    _act(a, "clear_customs", "customs")
    _act(a, "deliver", "carrier")
    s = store.load(a)
    workflow.log_verification(a, workflow.verify_bytes(store.resolve(s["state"]["documents"]["bill_of_lading"]["file"]).read_bytes(),
                                                       "BillOfLading_INV-24017.pdf"))
    workflow.tamper(a, "gross_weight")
    lines.append(f"{a}  INV-24017 robots: issued, endorsed exporter > bank > importer, surrendered, cleared, DELIVERED; "
                 "3 refused attempts; genuine + forged copy verified")

    # SH-002: an amendment (version 2), then negotiated to the bank, so a late amendment is refused.
    b = _run("02_HighDuty_Textiles_INV-24018.pdf")
    workflow.approve(b, WHO)
    rec = store.load(b)["state"]["record"]
    rec["packing"]["gross_weight_kg"] = 8010.0
    workflow.update_record(b, rec, WHO)
    workflow.amend(b, WHO, "Gross weight corrected after weighbridge check")
    _act(b, "transfer", "shipper", "bank")
    s = store.load(b)
    if s["state"]["risk"]["level"] == "HIGH":
        raise RuntimeError("amended shipment wrongly flagged as a duplicate of its own bill")
    old = s["state"]["anchor"]["history"][0]["leaves"][0]["file"]
    workflow.log_verification(b, workflow.verify_bytes(store.resolve(old).read_bytes(), "BillOfLading_INV-24018_version1.pdf"))
    lines.append(f"{b}  INV-24018 textiles: issued, AMENDED to version 2, endorsed to the bank; version 1 verifies as OUTDATED")

    # SH-003: issued and still held by the exporter, ready for live transfers.
    c = _run("03_MissingHS_Appliances_INV-24019.pdf")
    workflow.approve(c, WHO)
    lines.append(f"{c}  INV-24019 appliances: 4 HS codes classified by the agent; ISSUED, exporter holds it (do the transfers live)")

    # SH-004: red flags, left in review.
    d = _run("04_RedFlags_INV-24020.pdf")
    lines.append(f"{d}  INV-24020 red flags: risk HIGH, waiting in review (not issued)")

    # SH-005: the duplicate the contract refuses.
    e = _run("05_Duplicate_INV-24017.pdf")
    workflow.approve(e, WHO, "Released to show that the smart contract blocks a second bill")
    if store.load(e)["status"] != "blocked":
        raise RuntimeError("duplicate was not blocked")
    lines.append(f"{e}  INV-24017 again (new buyer): risk agent finds the bill on-chain; contract REFUSED the second bill")

    save_snapshot()
    for l in lines:
        log(l)
    log(f"saved {SNAPSHOT.relative_to(config.ROOT)}")
    return lines


def save_snapshot():
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    tmp = SNAPSHOT.with_suffix(".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for base, arc in ((config.RUNS_DIR, "runs"), (config.CHAIN_DIR, "chain_data")):
            for f in sorted(base.rglob("*")):
                if f.is_file() and not f.name.endswith(".tmp"):
                    z.write(f, f"{arc}/{f.relative_to(base).as_posix()}")
    tmp.replace(SNAPSHOT)


def has_snapshot() -> bool:
    return SNAPSHOT.exists()


def restore():
    """Replace runs/ and chain_data/ with the saved snapshot and restart the chain from its journal."""
    if not SNAPSHOT.exists():
        raise FileNotFoundError("No saved demo: run  python scripts/build_demo.py")
    if config.CHAIN_RPC_URL:
        raise RuntimeError("Restoring the demo needs the in-process chain (leave CHAIN_RPC_URL empty).")
    store.wipe_all()
    services.reset_ledger(wipe=True)
    with zipfile.ZipFile(SNAPSHOT) as z:
        for info in z.infolist():
            top, _, rest = info.filename.partition("/")
            if not rest or top not in ("runs", "chain_data") or ".." in Path(rest).parts:
                continue
            target = (config.RUNS_DIR if top == "runs" else config.CHAIN_DIR) / rest
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
    led = services.ledger()
    if led is None:
        raise RuntimeError(f"chain did not start: {services.ledger_error()}")
    return led.info()
