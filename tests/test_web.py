"""The HTTP API the page uses."""
import time

from fastapi.testclient import TestClient

from web.server import app

c = TestClient(app)


def test_meta_and_page():
    assert c.get("/").status_code == 200
    m = c.get("/api/meta").json()
    assert m["chain"]["contract"].startswith("0x")
    assert len(m["parties"]) == 6 and m["samples"]


def test_sample_to_ebl_over_http():
    sid = c.post("/api/shipments", params={"sample": "Scenario_2_HighDuty.pdf"}).json()["id"]
    for _ in range(200):
        v = c.get(f"/api/shipments/{sid}").json()
        if v["status"] != "analysing":
            break
        time.sleep(0.05)
    assert v["status"] == "review"
    if v["anchor"] is None:
        r = c.post(f"/api/shipments/{sid}/approve", json={"who": "web test", "note": "web test override if needed"}).json()
        assert r["status"] in ("anchored", "blocked")
        if r["status"] == "blocked":  # the same sample may already be issued by another test
            return
        bad = c.post(f"/api/shipments/{sid}/ledger", json={"action": "deliver", "as_role": "bank"}).json()
        assert bad["entry"]["ok"] is False
        ok = c.post(f"/api/shipments/{sid}/ledger", json={"action": "transfer", "as_role": "shipper", "to_role": "bank"}).json()
        assert ok["entry"]["ok"] and ok["shipment"]["bill"]["holder_role"] == "bank"
    chain = c.get("/api/chain").json()
    assert chain["blocks"] and chain["info"]["bills"] >= 1
