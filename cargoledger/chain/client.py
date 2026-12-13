"""Blockchain client for the TradeLedger contract.

Two ways to run the chain:

* in-process EVM (default): a real Ethereum Virtual Machine (py-evm) runs inside the server process. Every
  transaction is signed by the party's own private key and executed exactly as on Ethereum. The signed raw
  transactions are appended to a journal file; on restart they are replayed into a fresh chain, which is how
  any blockchain node rebuilds state: by re-executing the blocks it receives.
* RPC node: set CHAIN_RPC_URL (for example a local Anvil or Hardhat node at http://127.0.0.1:8545). The same
  signed transactions go to that node instead; it keeps the state itself.

Each business party has its own key pair, so the contract can check who is calling (msg.sender).
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from eth_account import Account
from eth_utils import keccak, to_checksum_address
from web3 import Web3
from web3.exceptions import ContractLogicError

from cargoledger import config

ROLE_CARRIER, ROLE_CUSTOMS = 1, 2
STATUS = {0: "None", 1: "Issued", 2: "Surrendered", 3: "Delivered"}
GENESIS_TS = 1767225600  # 2026-01-01T00:00:00Z: fixed so a replayed chain has the same history


@dataclass(frozen=True)
class Party:
    role: str
    name: str
    blurb: str
    key: str
    address: str


PARTY_INFO = [  # role, display name, what they do
    ("admin", "Consortium admin", "Deploys the contract and registers which wallets are carriers and customs."),
    ("carrier", "Oceanic Lines (carrier)", "Issues the Bill of Lading, may amend it before it is negotiated, releases the cargo."),
    ("shipper", "Exporter (shipper)", "First holder of the bill; endorses it to the bank to get paid under the letter of credit."),
    ("bank", "Trade bank (LC)", "Holds the bill as security, then endorses it to the buyer once the buyer pays."),
    ("consignee", "Importer (consignee)", "Final holder; surrenders the bill to the carrier to take delivery."),
    ("customs", "Customs authority", "Records clearance of the import entry; the carrier cannot release goods before it."),
]


def _party(role: str, name: str, blurb: str) -> Party:
    key = "0x" + keccak(text=f"cargoledger-demo-wallet:{role}").hex()  # deterministic demo keys, never real funds
    return Party(role, name, blurb, key, Account.from_key(key).address)


PARTIES: dict[str, Party] = {r: _party(r, n, b) for r, n, b in PARTY_INFO}
ADDR_ROLE = {p.address.lower(): p.role for p in PARTIES.values()}


class LedgerError(Exception):
    """The contract refused the transaction (a revert). The message is the contract's own reason."""


def shipment_id(invoice_number: str) -> bytes:
    """On-chain key of a shipment: keccak256 of the normalised invoice number. Same invoice, same key."""
    return keccak(text=" ".join(str(invoice_number or "").upper().split()))


def to_b32(hex_or_bytes) -> bytes:
    if isinstance(hex_or_bytes, (bytes, bytearray)):
        return bytes(hex_or_bytes)
    return bytes.fromhex(str(hex_or_bytes).removeprefix("0x"))


class Ledger:
    def __init__(self, data_dir: Path | None = None, rpc_url: str | None = None):
        self.data_dir = Path(data_dir or config.CHAIN_DIR)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.rpc_url = rpc_url if rpc_url is not None else config.CHAIN_RPC_URL
        self.lock = threading.RLock()
        art = json.loads((config.ROOT / "contracts" / "build" / "TradeLedger.json").read_text())
        self.abi, self.bytecode, self.compiler = art["abi"], art["bytecode"], art.get("compiler", "solc")
        self._tx_cache: dict[str, dict] = {}
        self.replay_note = ""
        if self.rpc_url:
            self._start_rpc()
        else:
            self._start_inprocess()

    # ------------------------------------------------------------------ startup
    @property
    def journal_path(self) -> Path:
        return self.data_dir / "journal.json"

    def _start_inprocess(self):
        from eth_tester import EthereumTester, PyEVMBackend
        from web3 import EthereumTesterProvider

        self.mode = "In-process EVM (py-evm)"
        self.backend = PyEVMBackend(genesis_parameters=PyEVMBackend.generate_genesis_params({"timestamp": GENESIS_TS}))
        self.tester = EthereumTester(self.backend)
        self.w3 = Web3(EthereumTesterProvider(self.tester))
        funder = self.w3.eth.accounts[0]
        for i, p in enumerate(PARTIES.values()):  # same funding transactions on every start
            self._set_next_timestamp(GENESIS_TS + 10 + i)
            self.w3.eth.send_transaction({"from": funder, "to": p.address, "value": Web3.to_wei(100, "ether")})
        journal = json.loads(self.journal_path.read_text()) if self.journal_path.exists() else []
        replayed = 0
        for entry in journal:
            try:
                self._set_next_timestamp(entry["ts"])
                self.w3.eth.send_raw_transaction(entry["raw"])
                replayed += 1
            except Exception as e:  # a journal that no longer replays: keep what did
                self.replay_note = f"journal replay stopped at entry {replayed + 1}: {e}"
                journal = journal[:replayed]
                self._write_journal(journal)
                break
        self.journal = journal
        self.replay_note = self.replay_note or (f"rebuilt from {replayed} journalled transactions" if replayed else "fresh chain")
        meta = self._read_meta()
        if meta.get("address") and self.w3.eth.get_code(meta["address"]) not in (b"", None):
            self.address = meta["address"]
        else:
            self.journal = []
            self._write_journal([])
            self._deploy()
        self.contract = self.w3.eth.contract(address=self.address, abi=self.abi)

    def _start_rpc(self):
        self.mode = f"RPC node at {self.rpc_url}"
        self.w3 = Web3(Web3.HTTPProvider(self.rpc_url, request_kwargs={"timeout": 15}))
        if not self.w3.is_connected():
            raise RuntimeError(f"cannot reach the chain at {self.rpc_url}")
        self.journal = []
        self.replay_note = "state kept by the node"
        dev = self.w3.eth.accounts[0] if self.w3.eth.accounts else None
        for p in PARTIES.values():  # fund demo wallets from the node's unlocked dev account
            if self.w3.eth.get_balance(p.address) < Web3.to_wei(1, "ether"):
                if not dev:
                    raise RuntimeError(f"wallet {p.address} ({p.role}) has no ETH and the node has no unlocked account to fund it")
                h = self.w3.eth.send_transaction({"from": dev, "to": p.address, "value": Web3.to_wei(100, "ether")})
                self.w3.eth.wait_for_transaction_receipt(h)
        meta = self._read_meta()
        key = f"rpc:{self.w3.eth.chain_id}"
        addr = meta.get(key)
        if addr and self.w3.eth.get_code(addr) not in (b"", None):
            self.address = addr
        else:
            self._deploy()
            meta[key] = self.address
            self._write_meta(meta)
        self.contract = self.w3.eth.contract(address=self.address, abi=self.abi)

    def _deploy(self):
        factory = self.w3.eth.contract(abi=self.abi, bytecode=self.bytecode)
        r = self._send("admin", factory.constructor(), deploy=True)
        self.address = to_checksum_address(r["contractAddress"])
        self.contract = self.w3.eth.contract(address=self.address, abi=self.abi)
        self._send("admin", self.contract.functions.grantRole(PARTIES["carrier"].address, ROLE_CARRIER))
        self._send("admin", self.contract.functions.grantRole(PARTIES["customs"].address, ROLE_CUSTOMS))
        if not self.rpc_url:
            self._write_meta({**self._read_meta(), "address": self.address})

    # ------------------------------------------------------------------ plumbing
    def _set_next_timestamp(self, ts: int):
        if self.rpc_url:
            return
        chain = self.backend.chain
        ts = max(int(ts), chain.get_canonical_head().timestamp + 1)
        chain.header = chain.header.copy(timestamp=ts)

    def _read_meta(self) -> dict:
        p = self.data_dir / "deployment.json"
        return json.loads(p.read_text()) if p.exists() else {}

    def _write_meta(self, meta: dict):
        (self.data_dir / "deployment.json").write_text(json.dumps(meta, indent=1))

    def _write_journal(self, journal: list):
        tmp = self.journal_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(journal, indent=0))
        tmp.replace(self.journal_path)

    def _send(self, role: str, call, deploy: bool = False) -> dict:
        """Sign `call` with `role`'s private key, simulate it (to surface the contract's revert reason without
        spending gas), then broadcast it and wait for the receipt."""
        party = PARTIES[role]
        with self.lock:
            tx = {"from": party.address, "nonce": self.w3.eth.get_transaction_count(party.address),
                  "chainId": self.w3.eth.chain_id, "gasPrice": max(self.w3.eth.gas_price * 2, Web3.to_wei(2, "gwei"))}
            try:
                tx["gas"] = int(call.estimate_gas({"from": party.address}) * 1.25) + 10_000
            except Exception as e:  # ContractLogicError on a node, TransactionFailed in py-evm
                if isinstance(e, ContractLogicError) or "revert" in str(e).lower():
                    raise LedgerError(_reason(e)) from None
                raise
            built = call.build_transaction(tx)
            signed = Account.sign_transaction(built, party.key)
            raw = signed.raw_transaction.hex()
            raw = raw if raw.startswith("0x") else "0x" + raw
            ts = int(time.time())
            self._set_next_timestamp(ts)
            h = self.w3.eth.send_raw_transaction(raw)
            receipt = self.w3.eth.wait_for_transaction_receipt(h, timeout=60)
            if receipt["status"] != 1:
                raise LedgerError("transaction reverted")
            if not self.rpc_url:
                self.journal.append({"ts": self.w3.eth.get_block(receipt["blockNumber"])["timestamp"], "raw": raw})
                self._write_journal(self.journal)
            return dict(receipt)

    def _receipt_summary(self, r: dict) -> dict:
        return {"tx": r["transactionHash"].to_0x_hex(), "block": r["blockNumber"], "gas": r["gasUsed"],
                "events": self._decode_events(r)}

    def _decode_events(self, receipt) -> list[dict]:
        out = []
        for ev in self.contract.events:
            name = ev.event_name
            try:
                logs = ev().process_receipt(receipt, errors=_DISCARD)
            except Exception:
                continue
            for lg in logs:
                out.append({"event": name, "log_index": lg["logIndex"], "args": {k: _jsonable(v) for k, v in lg["args"].items()}})
        return sorted(out, key=lambda e: e["log_index"])

    # ------------------------------------------------------------------ business actions
    def issue(self, invoice: str, bol_hash: str, bundle_root: str) -> dict:
        sid = shipment_id(invoice)
        call = self.contract.functions.issue(sid, invoice, to_b32(bol_hash), to_b32(bundle_root),
                                             PARTIES["shipper"].address, PARTIES["consignee"].address)
        return self._receipt_summary(self._send("carrier", call))

    def amend(self, invoice: str, bol_hash: str, bundle_root: str, reason: str, as_role: str = "carrier") -> dict:
        call = self.contract.functions.amend(shipment_id(invoice), to_b32(bol_hash), to_b32(bundle_root), reason[:120])
        return self._receipt_summary(self._send(as_role, call))

    def transfer(self, invoice: str, as_role: str, to_role: str) -> dict:
        call = self.contract.functions.transfer(shipment_id(invoice), PARTIES[to_role].address)
        return self._receipt_summary(self._send(as_role, call))

    def clear_customs(self, invoice: str, entry_hash: str, as_role: str = "customs") -> dict:
        call = self.contract.functions.clearCustoms(shipment_id(invoice), to_b32(entry_hash))
        return self._receipt_summary(self._send(as_role, call))

    def surrender(self, invoice: str, as_role: str) -> dict:
        return self._receipt_summary(self._send(as_role, self.contract.functions.surrender(shipment_id(invoice))))

    def deliver(self, invoice: str, as_role: str = "carrier") -> dict:
        return self._receipt_summary(self._send(as_role, self.contract.functions.deliver(shipment_id(invoice))))

    # ------------------------------------------------------------------ reads
    def bill(self, invoice: str) -> dict | None:
        b = self.contract.functions.getBill(shipment_id(invoice)).call()
        if b[6] == 0:
            return None
        return {"bol_hash": "0x" + b[0].hex(), "bundle_root": "0x" + b[1].hex(), "carrier": b[2], "shipper": b[3],
                "consignee": b[4], "holder": b[5], "holder_role": ADDR_ROLE.get(b[5].lower(), "unknown"),
                "status": STATUS[b[6]], "customs_cleared": b[7], "issued_at": b[8], "version": b[9], "transfers": b[10]}

    def verify_bol(self, invoice: str, file_hash: str) -> bool:
        return self.contract.functions.verifyBol(shipment_id(invoice), to_b32(file_hash)).call()

    def verify_document(self, invoice: str, leaf: str, proof: list[str]) -> bool:
        return self.contract.functions.verifyDocument(shipment_id(invoice), to_b32(leaf), [to_b32(p) for p in proof]).call()

    def history(self, invoice: str) -> list[dict]:
        """Every event the contract emitted for this shipment, oldest first: the bill's full, append-only history."""
        sid = shipment_id(invoice)
        out = []
        for ev in self.contract.events:
            name = ev.event_name
            if name == "RoleGranted":
                continue
            try:
                logs = ev().get_logs(from_block=0, argument_filters={"id": sid})
            except Exception:
                continue
            for lg in logs:
                blk = self.w3.eth.get_block(lg["blockNumber"])
                out.append({"event": name, "block": lg["blockNumber"], "tx": lg["transactionHash"].to_0x_hex(),
                            "ts": blk["timestamp"], "args": {k: _jsonable(v) for k, v in lg["args"].items() if k != "id"},
                            "_order": (lg["blockNumber"], lg["logIndex"])})
        out.sort(key=lambda e: e.pop("_order"))
        return out

    def info(self) -> dict:
        head = self.w3.eth.get_block("latest")
        return {"mode": self.mode, "chain_id": self.w3.eth.chain_id, "contract": self.address, "compiler": self.compiler,
                "head": head["number"], "head_hash": head["hash"].to_0x_hex(), "note": self.replay_note,
                "bills": self.contract.functions.shipmentCount().call(),
                "parties": [{"role": p.role, "name": p.name, "blurb": p.blurb, "address": p.address,
                             "balance": float(Web3.from_wei(self.w3.eth.get_balance(p.address), "ether"))} for p in PARTIES.values()]}

    def blocks(self, limit: int = 40) -> list[dict]:
        """Recent blocks with decoded transactions, newest first (the block explorer view)."""
        head = self.w3.eth.block_number
        out = []
        for n in range(head, max(-1, head - limit), -1):
            b = self.w3.eth.get_block(n, full_transactions=True)
            out.append({"number": n, "hash": b["hash"].to_0x_hex(), "parent": b["parentHash"].to_0x_hex(),
                        "ts": b["timestamp"], "gas_used": b["gasUsed"], "txs": [self._tx_view(t) for t in b["transactions"]]})
        return out

    def _tx_view(self, t) -> dict:
        h = t["hash"].to_0x_hex()
        if h in self._tx_cache:
            return self._tx_cache[h]
        r = self.w3.eth.get_transaction_receipt(h)
        frm = t["from"]
        view = {"hash": h, "from": frm, "from_role": ADDR_ROLE.get(frm.lower(), "node account"),
                "to": t["to"], "value_eth": float(Web3.from_wei(t["value"], "ether")), "gas": r["gasUsed"],
                "status": "success" if r["status"] == 1 else "reverted", "fn": "transfer ETH", "args": {}, "events": []}
        if t["to"] is None:
            view["fn"] = "deploy TradeLedger"
            view["to"] = r["contractAddress"]
        elif t["to"].lower() == self.address.lower():
            try:
                fn, args = self.contract.decode_function_input(t.get("input", t.get("data")))
                view["fn"], view["args"] = fn.fn_name, {k: _jsonable(v) for k, v in args.items()}
            except Exception:
                view["fn"] = "contract call"
            view["events"] = self._decode_events(r)
        self._tx_cache[h] = view
        return view


def _jsonable(v):
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex()
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, str) and v.startswith("0x") and len(v) == 42:
        return {"address": v, "role": ADDR_ROLE.get(v.lower(), "")}
    return v


def _reason(e: Exception) -> str:
    msg = getattr(e, "message", None) or str(e)
    msg = str(msg)
    for prefix in ("execution reverted: ", "execution reverted:", "VM Exception while processing transaction: revert "):
        if prefix in msg:
            msg = msg.split(prefix, 1)[1]
    return msg.strip().strip("'\"") or "reverted by the contract"


try:  # web3 >= 6
    from web3.logs import DISCARD as _DISCARD
except Exception:  # pragma: no cover
    _DISCARD = None
