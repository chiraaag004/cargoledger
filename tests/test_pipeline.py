"""Agents end to end on the sample invoices (offline), and document verification."""
import time
from pathlib import Path

import pytest

from cargoledger import config, store, workflow
from cargoledger.tools.offline_parser import parse
from cargoledger.tools.pdf_text import read_pdf

S = config.SAMPLES_DIR


def run(name: str) -> str:
    sid = store.create(name, (S / name).read_bytes())
    workflow.start_analysis(sid)
    for _ in range(200):
        if store.load(sid)["status"] != "analysing":
            break
        time.sleep(0.05)
    assert store.load(sid)["status"] == "review", store.load(sid).get("error")
    return sid


def test_parser_reads_every_sample():
    for p in sorted(S.glob("*.pdf")):
        pdf = read_pdf(p.read_bytes())
        if pdf.warnings:  # a scan with no OCR available here (no Gemini key, no Tesseract)
            continue
        rec = parse(pdf)
        assert rec["invoice_number"], p.name
        assert rec["goods"], p.name
        assert rec["routing"]["pol"] and rec["routing"]["pod"], p.name


def test_hs_codes_stay_strings():
    rec = parse(read_pdf((S / "01_Clean_Robots_INV-24017.pdf").read_bytes()))
    assert rec["goods"][0]["hs_code"] == "8479.50"


def test_clean_shipment_issues_and_verifies():
    sid = run("01_Clean_Robots_INV-24017.pdf")
    s = store.load(sid)["state"]
    assert s["risk"]["level"] == "LOW"
    assert not [f for f in s["validation"] if f["severity"] == "critical"]
    out = workflow.approve(sid, "tester")
    assert out["status"] == "anchored"
    bol = store.resolve(out["state"]["documents"]["bill_of_lading"]["file"]).read_bytes()
    assert workflow.verify_bytes(bol)["verdict"] == "authentic"
    forged = workflow.tamper(sid, "gross_weight")
    assert forged["verdict"] == "tampered" and forged["diff"]


def test_documents_are_deterministic():
    from cargoledger.agents.drafter import draw_bol

    rec = parse(read_pdf((S / "01_Clean_Robots_INV-24017.pdf").read_bytes()))
    ctx = {"shipment_id": "0x" + "ab" * 32, "contract": "0x" + "cd" * 20, "chain_id": 1}
    a, b = Path(config.RUNS_DIR) / "a.pdf", Path(config.RUNS_DIR) / "b.pdf"
    draw_bol(rec, a, ctx, 1)
    draw_bol(rec, b, ctx, 1)
    assert a.read_bytes() == b.read_bytes()


def test_missing_hs_codes_are_classified():
    sid = run("03_MissingHS_Appliances_INV-24019.pdf")
    lines = store.load(sid)["state"]["customs"]["lines"]
    codes = [l["hs_code"] for l in lines]
    assert codes == ["8516.71", "7323.93", "8539.52", "8413.70"]
    assert all(l["origin"] != "invoice" for l in lines)


def test_red_flags_need_override():
    sid = run("04_RedFlags_INV-24020.pdf")
    s = store.load(sid)["state"]
    codes = {f["code"] for f in s["validation"] + s["risk"]["findings"]}
    assert {"net_gt_gross", "denied_party", "controlled_goods", "under_declared"} <= codes
    with pytest.raises(workflow.WorkflowError, match="override"):
        workflow.approve(sid, "tester")


def test_duplicate_invoice_refused_by_contract():
    first = [x for x in store.all_ids() if store.load(x)["status"] == "anchored"]
    assert first, "needs the clean shipment issued first"
    sid = run("05_Duplicate_INV-24017.pdf")
    s = store.load(sid)["state"]
    assert any(f["code"] == "already_on_chain" for f in s["risk"]["findings"])
    out = workflow.approve(sid, "tester", "checking the contract blocks it")
    assert out["status"] == "blocked"
    assert "already issued" in out["state"]["anchor"]["error"]


def test_edit_then_amend_creates_version_two():
    sid = run("02_HighDuty_Textiles_INV-24018.pdf")
    workflow.approve(sid, "tester")
    rec = store.load(sid)["state"]["record"]
    rec["packing"]["gross_weight_kg"] = 8000.0
    workflow.update_record(sid, rec, "tester")
    assert not any(f["code"] == "already_on_chain" for f in store.load(sid)["state"]["risk"]["findings"])
    out = workflow.amend(sid, "tester", "weighbridge correction")
    assert out["state"]["anchor"]["version"] == 2
    v1 = out["state"]["anchor"]["history"][0]["leaves"][0]["file"]
    assert workflow.verify_bytes(store.resolve(v1).read_bytes())["verdict"] == "superseded"
