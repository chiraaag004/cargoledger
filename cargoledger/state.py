"""Shared state passed between the agents (LangGraph nodes).

Keys written by agents that run in parallel (quoting and customs) are disjoint, and the step log uses an
append reducer, so the parallel branches never overwrite each other."""
from __future__ import annotations

import operator
import time
from typing import Annotated, Any, TypedDict


class ShipmentState(TypedDict, total=False):
    shipment_id: str
    source_name: str
    source_bytes: bytes
    doc: dict              # text, method, pages, ocr_pages, warnings
    record: dict           # the golden record
    extraction: dict       # how it was extracted, evidence check, cross-check against the parser
    validation: list       # findings from the validator
    quote: dict
    customs: dict
    risk: dict
    documents: dict        # generated PDFs: kind -> {file, sha256}
    anchor: dict           # what the notary put on-chain
    amend_reason: str      # reviewer's reason when re-issuing corrected documents
    trace: Annotated[list, operator.add]


def step(agent: str, action: str, summary: str, started: float, *, kind: str = "rule", details: Any = None,
         status: str = "ok") -> list[dict]:
    """One entry of the agent log, returned as a one-element list for the append reducer.
    kind: 'ai' (a model call), 'rule' (deterministic code), 'chain' (a blockchain transaction), 'human'."""
    return [{"agent": agent, "action": action, "summary": summary, "kind": kind, "status": status,
             "ms": int((time.time() - started) * 1000), "at": time.time(), "details": details}]


def finding(severity: str, code: str, message: str, *, field: str | None = None, agent: str = "") -> dict:
    """severity: critical (blocks release), warning (reviewer should look), info."""
    return {"severity": severity, "code": code, "message": message, "field": field, "agent": agent}
