"""Process-wide singletons: the blockchain client and the shipment store."""
from __future__ import annotations

import threading

_lock = threading.Lock()
_ledger = None
_ledger_error: str | None = None


def ledger():
    """The chain client, started on first use. Returns None (and remembers why) if the chain cannot start."""
    global _ledger, _ledger_error
    with _lock:
        if _ledger is None and _ledger_error is None:
            try:
                from cargoledger.chain.client import Ledger

                _ledger = Ledger()
            except Exception as e:  # e.g. RPC node not running
                _ledger_error = f"{type(e).__name__}: {e}"
        return _ledger


def ledger_error() -> str | None:
    return _ledger_error


def reset_ledger(wipe: bool = False):
    """Forget the client (and optionally the in-process chain's journal) so the next call starts fresh."""
    global _ledger, _ledger_error
    from cargoledger import config

    with _lock:
        _ledger, _ledger_error = None, None
        if wipe:
            for name in ("journal.json", "deployment.json"):
                p = config.CHAIN_DIR / name
                if p.exists():
                    p.unlink()
