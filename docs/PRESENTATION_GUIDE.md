# Presenting CargoLedger

## Before you start

* Put `LLM_MODE=offline` in `.env` (copy `.env.example` if there is no `.env`), then `python run.py`.
* The app opens with five **saved runs** (README, "Saved demo runs"). Nothing needs an AI call during the talk.
* If you click around while rehearsing, reset afterwards: **Chain → Restore the saved demo runs**.
* Keep this page open, and have the forged PDF ready (Verify view → *download it*).

## Talk track (about 8 minutes)

**1. The problem (1 min).** A Bill of Lading is a document of title: whoever holds the original owns the cargo.
Five organisations depend on it (carrier, exporter, bank, importer, customs) and none of them trusts the others'
database. Paper bills move by courier, and forged or duplicate bills let the same cargo be financed twice.

**2. What the agents did (1 min, SH-003).** Open **SH-003**. In Agents, show the step log: extract, validate,
quote and customs in parallel, risk. In Review, the HS codes the customs agent assigned (one marked *confirm*),
and the evidence dots. Say: the agents prepare, a person approves, and only then does anything touch the chain.
Then **SH-004**: risk HIGH, and why (screened consignee, dual-use goods, net above gross).

**3. Anchoring (1 min, SH-001 → Docs).** The three PDFs, their SHA-256 fingerprints, the Merkle tree. Only the
32-byte root and the B/L hash went on-chain, in one transaction signed by the carrier's key.

**4. Title transfer, live (2 min, SH-003 → eBL).** First try something illegal: act as the bank and click
*Release the cargo*. The contract refuses with its own reason and nothing is spent. Then do the legal path live:
exporter → bank → importer, customs clears, importer surrenders, carrier releases. Then open **SH-001 → eBL**
for a finished history, and **Chain** to show the blocks linked by parent hash.

**5. Fraud attempts (2 min).** **SH-001 → Verify → Forge a copy & verify**: an identical-looking PDF, verdict
TAMPERED, the changed line shown. **SH-005 → eBL**: the same invoice again; even with a human override the
contract refused a second bill. **SH-002 → Docs**: two versions; the amendment is recorded, never erased.

## Questions to expect, with honest answers

**“Why a blockchain and not a database?”** A database is right when one party can be trusted to run it. Here the
parties have conflicting incentives: a bank that paid against a bill does not want the carrier able to rewrite
it. The chain gives a shared record no single member can edit, with the rules executed the same way by every
node. If one trusted operator existed, a signed append-only log would be simpler; that is the honest counterpoint.

**“Your chain runs on one laptop. Where is the decentralisation?”** In the demo, nowhere, and I say so. The
contract and client are standard Ethereum: the same code runs against any node (`CHAIN_RPC_URL`), and a real
deployment would be a permissioned consortium chain run by carriers, banks and customs.

**“What stops someone anchoring a false document?”** Nothing on the chain: it proves integrity, not truth (the
oracle problem). That is why the AI checks and the human approval happen before anchoring, and why only a
registered carrier wallet can issue.

**“Why not store the PDFs on-chain?”** Cost and privacy. Prices and parties are commercially sensitive. A hash
commits to the file without revealing it; whoever holds the file can prove it matches.

**“Why a Merkle tree?”** One 32-byte root commits all the documents. Any single document can be proved with a
couple of sibling hashes (`verifyDocument`) without revealing the others.

**“What if a document needs correcting?”** The carrier can amend while the exporter still holds the bill. Once
a bank holds it, the contract refuses. Old fingerprints stay in the event history, and an old version verifies
as OUTDATED.

**“Is the AI reliable?”** Not by itself. Every value is checked against the source text, Gemini's output is
compared with an independent parser, rule agents recheck after every human edit, and nothing is issued without
approval. Offline mode uses no model at all.

**“Gas costs?”** Issuing about 234k gas, each transfer about 35–53k (shown in the explorer). On a consortium chain
gas is an accounting unit; on a public L2 it would be cents per bill.

**“Is an electronic Bill of Lading legally valid?”** It needs a legal framework. UNCITRAL's Model Law on
Electronic Transferable Records provides one; the UK adopted it in the Electronic Trade Documents Act 2023.

**“How are keys managed?”** In the demo they come from fixed seeds so the chain can be replayed. In reality each
organisation would hold its own key in an HSM or custody wallet, and losing it is a real operational risk.

## Weak spots to fix if there is time

* Duty rates and screening lists are illustrative, not official.
* The invoice number is on-chain in clear text; hashing it too would hide even that.
* One shipper/bank/consignee wallet is shared by all demo shipments; real parties would register their own.
