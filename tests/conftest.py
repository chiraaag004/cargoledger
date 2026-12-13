"""Tests run offline (no Gemini) against a throw-away chain and shipment store."""
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="cargoledger-test-")
os.environ["CARGOLEDGER_RUNS"] = str(Path(_tmp) / "runs")
os.environ["CARGOLEDGER_CHAIN_DIR"] = str(Path(_tmp) / "chain")
os.environ["LLM_MODE"] = "offline"
os.environ.pop("CHAIN_RPC_URL", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
