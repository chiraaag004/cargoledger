"""The agent workflow, as two LangGraph graphs with a human gate between them.

    analysis:  extract ─▶ validate ─┬▶ quote ──┐
                                    └▶ customs ┴▶ risk ─▶ (stop: human review)
    release:   draft ─▶ notarize ─▶ (on-chain)

Quoting and customs run in parallel branches. Nothing is drawn or put on-chain until a person has reviewed and
approved the record: the release graph only runs from the reviewer's approval."""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from cargoledger.agents.customs import customs_node
from cargoledger.agents.drafter import drafter_node
from cargoledger.agents.extractor import extraction_node
from cargoledger.agents.notary import notary_node
from cargoledger.agents.quoting import quoting_node
from cargoledger.agents.risk import risk_node
from cargoledger.agents.validator import validation_node
from cargoledger.state import ShipmentState

NODES = {  # node -> (agent, what it does) for the UI
    "extract": ("Extractor", "Reads the PDF (OCR for scans) and builds the shipment record; every value is checked against the source text."),
    "validate": ("Validator", "Completeness, arithmetic and weight rules."),
    "quote": ("Quoting", "Looks up the lane in the rate sheet; containers or chargeable weight; surcharges."),
    "customs": ("Customs", "Classifies lines without an HS code against the reference table; duty per line."),
    "risk": ("Risk", "Party screening, controlled goods, valuation patterns, and a duplicate check on the blockchain."),
    "review": ("You", "Correct the record, decide on flags, approve. Nothing is issued without this."),
    "draft": ("Drafter", "Draws the Bill of Lading, quote and customs entry as deterministic PDFs."),
    "notarize": ("Notary", "Fingerprints the documents, builds the Merkle tree and issues the eBL on-chain."),
}


def build_analysis():
    g = StateGraph(ShipmentState)
    g.add_node("extract", extraction_node)
    g.add_node("validate", validation_node)
    g.add_node("quote", quoting_node)
    g.add_node("customs", customs_node)
    g.add_node("risk", risk_node)
    g.add_edge(START, "extract")
    g.add_edge("extract", "validate")
    g.add_edge("validate", "quote")
    g.add_edge("validate", "customs")
    g.add_edge(["quote", "customs"], "risk")
    g.add_edge("risk", END)
    return g.compile()


def build_release():
    g = StateGraph(ShipmentState)
    g.add_node("draft", drafter_node)
    g.add_node("notarize", notary_node)
    g.add_edge(START, "draft")
    g.add_edge("draft", "notarize")
    g.add_edge("notarize", END)
    return g.compile()


analysis_graph = build_analysis()
release_graph = build_release()
