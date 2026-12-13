"""The smart contract's business rules, exercised through the Python client (real EVM, real signatures)."""
import pytest

from cargoledger import services
from cargoledger.chain.client import LedgerError
from cargoledger.tools import merkle

H1, H2 = "0x" + "11" * 32, "0x" + "22" * 32


@pytest.fixture(scope="module")
def led():
    return services.ledger()


def test_issue_once_per_invoice(led):
    led.issue("T-1", H1, H2)
    with pytest.raises(LedgerError, match="already issued"):
        led.issue("T-1", H1, H2)
    assert led.bill("T-1")["holder_role"] == "shipper"


def test_only_carrier_can_issue(led):
    call = led.contract.functions.issue(b"\x01" * 32, "X", bytes.fromhex("11" * 32), bytes.fromhex("22" * 32),
                                        led.address, led.address)
    with pytest.raises(LedgerError, match="registered carrier"):
        led._send("bank", call)


def test_full_lifecycle_and_rejections(led):
    led.issue("T-2", H1, H2)
    with pytest.raises(LedgerError, match="current holder"):
        led.transfer("T-2", "bank", "consignee")
    led.transfer("T-2", "shipper", "bank")
    with pytest.raises(LedgerError, match="negotiated"):
        led.amend("T-2", H2, H1, "late change")
    with pytest.raises(LedgerError, match="named consignee"):
        led.surrender("T-2", "bank")
    led.transfer("T-2", "bank", "consignee")
    with pytest.raises(LedgerError, match="only customs"):
        led.clear_customs("T-2", H1, as_role="carrier")
    led.surrender("T-2", "consignee")
    with pytest.raises(LedgerError, match="customs not cleared"):
        led.deliver("T-2")
    led.clear_customs("T-2", H1)
    with pytest.raises(LedgerError, match="issuing carrier"):
        led.deliver("T-2", as_role="consignee")
    led.deliver("T-2")
    with pytest.raises(LedgerError, match="not surrendered"):
        led.deliver("T-2")
    events = [e["event"] for e in led.history("T-2")]
    assert events == ["BillIssued", "BillTransferred", "BillTransferred", "BillSurrendered", "CustomsCleared", "GoodsDelivered"]


def test_amend_while_shipper_holds(led):
    led.issue("T-3", H1, H2)
    led.amend("T-3", H2, H1, "corrected weight")
    b = led.bill("T-3")
    assert b["version"] == 2 and b["bol_hash"] == H2


def test_merkle_proof_verifies_on_chain(led):
    leaves = [merkle.sha256_hex(bytes([i]) * 10) for i in range(4)]
    tree = merkle.build(leaves)
    led.issue("T-4", leaves[0], tree["root"])
    for i, leaf in enumerate(leaves):
        assert led.verify_document("T-4", leaf, merkle.proof(tree["levels"], i))
    assert not led.verify_document("T-4", merkle.sha256_hex(b"forged"), merkle.proof(tree["levels"], 0))


def test_chain_survives_restart(led):
    before = led.bill("T-2")
    services.reset_ledger()
    again = services.ledger()
    assert again.bill("T-2") == before
    assert "rebuilt from" in again.replay_note
