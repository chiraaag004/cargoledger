"""Shipment storage: one folder per shipment under runs/ (source PDF, generated documents, state.json).

This is each party's private, off-chain storage. Only fingerprints leave it, to the blockchain."""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
from pathlib import Path

from cargoledger import config

_lock = threading.RLock()


def run_dir(sid: str) -> Path:
    return config.RUNS_DIR / sid


def rel(p) -> str:
    """How a file inside runs/ is recorded in state.json: relative and with forward slashes, so a saved run
    still opens after the project folder is copied to another place or another computer."""
    p = Path(p)
    try:
        return p.resolve().relative_to(config.RUNS_DIR.resolve()).as_posix()
    except ValueError:
        return str(p)


def resolve(p) -> Path:
    """The real location of a recorded file. Also accepts absolute paths written by older versions."""
    s = str(p)
    if Path(s).is_absolute() and Path(s).exists():
        return Path(s)
    parts = [x for x in re.split(r"[\\/]+", s) if x]
    for i, part in enumerate(parts):
        if re.fullmatch(r"SH-\d+", part):
            return config.RUNS_DIR.joinpath(*parts[i:])
    return config.RUNS_DIR / s


def _path(sid: str) -> Path:
    return run_dir(sid) / "state.json"


def create(source_name: str, data: bytes) -> str:
    with _lock:
        config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
        nums = [int(p.name[3:]) for p in config.RUNS_DIR.glob("SH-*") if p.name[3:].isdigit()]
        sid = f"SH-{(max(nums) + 1) if nums else 1:03d}"
        d = run_dir(sid)
        d.mkdir(parents=True)
        (d / "source.pdf").write_bytes(data)
        save({"id": sid, "created": time.time(), "source_name": source_name, "status": "new", "live": None, "error": None,
              "state": {}, "review": None, "ledger_log": [], "edits": [], "verifications": []})
        return sid


def load(sid: str) -> dict:
    with _lock:
        p = _path(sid)
        if not p.exists():
            raise KeyError(sid)
        return json.loads(p.read_text(encoding="utf-8"))


def save(obj: dict):
    with _lock:
        p = _path(obj["id"])
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(obj, indent=1, default=str), encoding="utf-8")
        tmp.replace(p)


def source_bytes(sid: str) -> bytes:
    return (run_dir(sid) / "source.pdf").read_bytes()


def all_ids() -> list[str]:
    if not config.RUNS_DIR.exists():
        return []
    return sorted((p.name for p in config.RUNS_DIR.glob("SH-*") if (p / "state.json").exists()), reverse=True)


def summaries() -> list[dict]:
    out = []
    for sid in all_ids():
        try:
            s = load(sid)
        except Exception:
            continue
        rec = (s.get("state") or {}).get("record") or {}
        anchor = (s.get("state") or {}).get("anchor") or {}
        out.append({"id": sid, "source_name": s["source_name"], "status": s["status"], "invoice": rec.get("invoice_number"),
                    "risk": ((s.get("state") or {}).get("risk") or {}).get("level"), "anchored": bool(anchor.get("ok")),
                    "created": s["created"]})
    return out


def others_with_invoice(sid: str | None, invoice: str | None) -> list[str]:
    if not invoice:
        return []
    key = " ".join(invoice.upper().split())
    out = []
    for other in all_ids():
        if other == sid:
            continue
        try:
            rec = (load(other).get("state") or {}).get("record") or {}
        except Exception:
            continue
        if " ".join(str(rec.get("invoice_number") or "").upper().split()) == key:
            out.append(other)
    return out


def wipe_all():
    with _lock:
        if config.RUNS_DIR.exists():
            shutil.rmtree(config.RUNS_DIR)
        config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
