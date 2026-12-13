"""Document fingerprints and the Merkle tree that commits a whole shipment bundle in one 32-byte root.

Leaves are SHA-256 hashes of the files. Inner nodes are keccak256(sorted(left, right)), the same rule the
TradeLedger contract's verifyDocument() uses, so a proof built here verifies on-chain. Sorting each pair means a
proof is just a list of sibling hashes (no left/right flags)."""
from __future__ import annotations

import hashlib
import json

from eth_utils import keccak


def sha256_hex(data: bytes) -> str:
    return "0x" + hashlib.sha256(data).hexdigest()


def canonical_json(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def _b(h: str) -> bytes:
    return bytes.fromhex(h.removeprefix("0x"))


def _pair(a: str, b: str) -> str:
    x, y = sorted([_b(a), _b(b)])
    return "0x" + keccak(x + y).hex()


def build(leaves: list[str]) -> dict:
    """Returns {"root", "levels"}; levels[0] are the leaves. An odd node is carried up unchanged."""
    if not leaves:
        raise ValueError("no leaves")
    levels = [list(leaves)]
    while len(levels[-1]) > 1:
        cur, nxt = levels[-1], []
        for i in range(0, len(cur), 2):
            nxt.append(_pair(cur[i], cur[i + 1]) if i + 1 < len(cur) else cur[i])
        levels.append(nxt)
    return {"root": levels[-1][0], "levels": levels}


def proof(levels: list[list[str]], index: int) -> list[str]:
    out = []
    for level in levels[:-1]:
        sib = index ^ 1
        if sib < len(level):
            out.append(level[sib])
        index //= 2
    return out


def verify(leaf: str, proof_: list[str], root: str) -> bool:
    node = leaf
    for p in proof_:
        node = _pair(node, p)
    return node.lower() == root.lower()
