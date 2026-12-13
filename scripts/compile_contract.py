"""Recompile contracts/TradeLedger.sol into contracts/build/TradeLedger.json (ABI + bytecode).

The compiled file is already included, so you only need this after editing the contract:

    pip install py-solc-x
    python scripts/compile_contract.py

py-solc-x downloads the official solc 0.8.24 compiler the first time. After recompiling, delete chain_data/
(or use "Delete all shipments and start a new chain" in the app) so the new bytecode is deployed."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "contracts" / "TradeLedger.sol"
OUT = ROOT / "contracts" / "build" / "TradeLedger.json"
VERSION = "0.8.24"


def main():
    import solcx

    if VERSION not in [str(v) for v in solcx.get_installed_solc_versions()]:
        print(f"downloading solc {VERSION} …")
        solcx.install_solc(VERSION)
    out = solcx.compile_standard({
        "language": "Solidity",
        "sources": {"TradeLedger.sol": {"content": SRC.read_text(encoding="utf-8")}},
        "settings": {"optimizer": {"enabled": True, "runs": 200}, "evmVersion": "paris",
                     "outputSelection": {"*": {"*": ["abi", "evm.bytecode.object", "evm.deployedBytecode.object"]}}},
    }, solc_version=VERSION)
    c = out["contracts"]["TradeLedger.sol"]["TradeLedger"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"contractName": "TradeLedger", "compiler": f"solc {VERSION}", "evmVersion": "paris",
                               "optimizer": {"enabled": True, "runs": 200}, "abi": c["abi"],
                               "bytecode": "0x" + c["evm"]["bytecode"]["object"],
                               "deployedBytecode": "0x" + c["evm"]["deployedBytecode"]["object"]}, indent=1), encoding="utf-8")
    print(f"wrote {OUT} ({len(c['evm']['bytecode']['object']) // 2} bytes of bytecode)")


if __name__ == "__main__":
    main()
