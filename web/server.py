"""CargoLedger web app: a JSON API over the agents and the chain, plus the single-page reviewer UI in web/static.

    python run.py                      (opens http://localhost:8000)
    python -m uvicorn web.server:app --port 8000
"""
from __future__ import annotations

import base64
import secrets
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi import Body, FastAPI, File, HTTPException, UploadFile  # noqa: E402
from fastapi import Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from cargoledger import config, demo, services, store, workflow  # noqa: E402
from cargoledger.chain.client import PARTIES  # noqa: E402
from cargoledger.graph import NODES  # noqa: E402
from cargoledger.llm import mode_label  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"


def _startup():
    """Restore the saved demo on an empty disk (hosted), then start the chain so the first page loads fast."""
    if config.DEMO_AUTORESTORE and not store.all_ids() and demo.has_snapshot() and not config.CHAIN_RPC_URL:
        try:
            demo.restore()
            print("CargoLedger: restored the saved demo runs")
        except Exception as e:  # never block start-up
            print(f"CargoLedger: demo restore failed: {e}")
    services.ledger()


@asynccontextmanager
async def lifespan(_app):
    _startup()
    yield


app = FastAPI(title="CargoLedger", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def password_gate(request: Request, call_next):
    """With DEMO_PASSWORD set, the browser asks for it once (any user name); /healthz stays open for the host."""
    if config.DEMO_PASSWORD and request.url.path != "/healthz":
        ok = False
        h = request.headers.get("authorization", "")
        if h.startswith("Basic "):
            try:
                _, _, pw = base64.b64decode(h[6:]).decode("utf-8").partition(":")
                ok = secrets.compare_digest(pw.encode(), config.DEMO_PASSWORD.encode())
            except Exception:
                ok = False
        if not ok:
            return Response("Password required", status_code=401, headers={"WWW-Authenticate": 'Basic realm="CargoLedger"'})
    return await call_next(request)


@app.get("/healthz")
def healthz():
    return {"ok": True, "chain": services.ledger() is not None}


def _err(e: Exception, code: int = 400):
    raise HTTPException(code, str(e))


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/meta")
def meta():
    led = services.ledger()
    chain = led.info() if led else {"error": services.ledger_error()}
    samples = sorted(p.name for p in config.SAMPLES_DIR.glob("*.pdf"))
    return {"llm": mode_label(), "llm_on": config.llm_enabled(), "chain": chain, "samples": samples,
            "nodes": [{"id": k, "agent": v[0], "does": v[1]} for k, v in NODES.items()],
            "parties": [{"role": p.role, "name": p.name, "blurb": p.blurb, "address": p.address} for p in PARTIES.values()],
            "tampers": {k: v[0] for k, v in workflow.TAMPERS.items()}, "demo_snapshot": demo.has_snapshot() and not config.CHAIN_RPC_URL}


@app.get("/api/shipments")
def shipments():
    return store.summaries()


@app.post("/api/shipments")
async def create_shipment(file: UploadFile | None = File(None), sample: str | None = None):
    if file is not None:
        data, name = await file.read(), file.filename or "upload.pdf"
    elif sample:
        p = (config.SAMPLES_DIR / Path(sample).name)
        if not p.exists():
            _err(KeyError(f"no sample {sample}"), 404)
        data, name = p.read_bytes(), p.name
    else:
        _err(ValueError("send a PDF file or a sample name"))
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        _err(ValueError(f"File too large (limit {config.MAX_UPLOAD_MB} MB)."))
    if not data.startswith(b"%PDF"):
        _err(ValueError("That is not a PDF."))
    sid = store.create(name, data)
    workflow.start_analysis(sid)
    return {"id": sid}


def _view(sid: str) -> dict:
    try:
        s = store.load(sid)
    except KeyError:
        _err(KeyError(f"no shipment {sid}"), 404)
    st = s.get("state") or {}
    docs = {}
    for kind, d in (st.get("documents") or {}).items():
        leaf = next((l for l in (st.get("anchor") or {}).get("leaves", []) if l["kind"] == kind), {})
        docs[kind] = {"title": d["title"], "url": f"/api/shipments/{sid}/doc/{kind}?v={(st.get('anchor') or {}).get('version', 0)}",
                      "sha256": leaf.get("sha256"), "name": store.resolve(d["file"]).name}
    bill, history = None, []
    led = services.ledger()
    inv = (st.get("record") or {}).get("invoice_number")
    if led and inv and s["status"] in ("anchored", "blocked"):
        try:
            bill, history = led.bill(inv), led.history(inv)
        except Exception:
            pass
    doc = dict(st.get("doc") or {})
    return {k: s.get(k) for k in ("id", "source_name", "status", "live", "error", "created", "review", "ledger_log", "edits",
                                  "verifications", "dirty")} | {
        "doc": doc, "record": st.get("record"), "extraction": st.get("extraction"), "validation": st.get("validation") or [],
        "quote": st.get("quote"), "customs": st.get("customs"), "risk": st.get("risk"), "documents": docs,
        "anchor": st.get("anchor"), "trace": st.get("trace") or [], "bill": bill, "history": history,
        "criticals": len(workflow.open_criticals(s)) if st else 0, "source_url": f"/api/shipments/{sid}/source"}


@app.get("/api/shipments/{sid}")
def shipment(sid: str):
    return _view(sid)


@app.post("/api/shipments/{sid}/rerun")
def rerun(sid: str):
    try:
        workflow.start_analysis(sid)
    except (workflow.WorkflowError, KeyError) as e:
        _err(e)
    return _view(sid)


@app.put("/api/shipments/{sid}/record")
def put_record(sid: str, body: dict = Body(...)):
    try:
        workflow.update_record(sid, body["record"], body.get("who") or "Reviewer")
    except (workflow.WorkflowError, KeyError, ValueError) as e:
        _err(e)
    return _view(sid)


@app.post("/api/shipments/{sid}/approve")
def approve(sid: str, body: dict = Body(default={})):
    try:
        workflow.approve(sid, body.get("who") or "Reviewer", body.get("note") or "")
    except (workflow.WorkflowError, KeyError) as e:
        _err(e)
    return _view(sid)


@app.post("/api/shipments/{sid}/amend")
def amend(sid: str, body: dict = Body(default={})):
    try:
        workflow.amend(sid, body.get("who") or "Reviewer", body.get("reason") or "")
    except (workflow.WorkflowError, KeyError) as e:
        _err(e)
    return _view(sid)


@app.post("/api/shipments/{sid}/ledger")
def ledger_action(sid: str, body: dict = Body(...)):
    try:
        entry = workflow.ledger_action(sid, body["action"], body["as_role"], body.get("to_role"))
    except (workflow.WorkflowError, KeyError) as e:
        _err(e)
    return {"entry": entry, "shipment": _view(sid)}


@app.get("/api/shipments/{sid}/source")
def source(sid: str):
    p = store.run_dir(sid) / "source.pdf"
    if not p.exists():
        _err(KeyError("no source"), 404)
    return FileResponse(p, media_type="application/pdf", headers={"Cache-Control": "no-store"})


@app.get("/api/shipments/{sid}/doc/{kind}")
def doc(sid: str, kind: str, download: int = 0):
    s = store.load(sid)
    d = ((s.get("state") or {}).get("documents") or {}).get(kind)
    f = store.resolve(d["file"]) if d else None
    if not f or not f.exists():
        _err(KeyError("no such document"), 404)
    return FileResponse(f, media_type="application/pdf", filename=f.name if download else None,
                        headers={"Cache-Control": "no-store"})


@app.get("/api/shipments/{sid}/tampered/{name}")
def tampered(sid: str, name: str, download: int = 0):
    p = store.run_dir(sid) / "tampered" / Path(name).name
    if not p.exists():
        _err(KeyError("no such file"), 404)
    return FileResponse(p, media_type="application/pdf", filename=p.name if download else None, headers={"Cache-Control": "no-store"})


@app.post("/api/shipments/{sid}/tamper")
def make_tamper(sid: str, body: dict = Body(default={})):
    try:
        return workflow.tamper(sid, body.get("kind") or "gross_weight")
    except (workflow.WorkflowError, KeyError) as e:
        _err(e)


@app.post("/api/shipments/{sid}/verify-issued")
def verify_issued(sid: str, body: dict = Body(default={})):
    s = store.load(sid)
    kind = body.get("kind") or "bill_of_lading"
    d = ((s.get("state") or {}).get("documents") or {}).get(kind)
    if not d:
        _err(KeyError("document not issued yet"))
    f = store.resolve(d["file"])
    res = workflow.verify_bytes(f.read_bytes(), f.name)
    workflow.log_verification(sid, res)
    return res


@app.post("/api/verify")
async def verify_upload(file: UploadFile = File(...)):
    data = await file.read()
    try:
        res = workflow.verify_bytes(data, file.filename or "upload")
    except workflow.WorkflowError as e:
        _err(e)
    workflow.log_verification(res.get("shipment"), res)
    return res


@app.get("/api/chain")
def chain(limit: int = 30):
    led = services.ledger()
    if not led:
        return JSONResponse({"error": services.ledger_error()}, status_code=503)
    return {"info": led.info(), "blocks": led.blocks(min(max(limit, 1), 200))}


@app.post("/api/reset")
def reset(body: dict = Body(default={})):
    """Demo reset. mode "demo": put back the saved demo runs (demo/demo_snapshot.zip). Otherwise: remove all
    shipments and (in-process mode) start a brand-new chain."""
    if body.get("confirm") != "RESET":
        _err(ValueError("send {\"confirm\": \"RESET\"}"))
    if body.get("mode") == "demo":
        try:
            info = demo.restore()
        except Exception as e:
            _err(e)
        return {"ok": True, "at": time.time(), "bills": info["bills"]}
    store.wipe_all()
    services.reset_ledger(wipe=not config.CHAIN_RPC_URL)
    services.ledger()
    return {"ok": True, "at": time.time()}


def main():
    import threading
    import webbrowser

    import uvicorn

    url = f"http://localhost:{config.PORT}"
    print(f"CargoLedger on {url}  ·  AI: {mode_label()}")
    if not config.ON_RAILWAY:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
