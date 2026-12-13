# CargoLedger: AI agents for shipping documents + an electronic Bill of Lading on a blockchain

CargoLedger reads a commercial invoice / packing list (text PDF or scan), builds a structured shipment record
with a team of agents, and lets a reviewer correct and approve it. On approval it draws the **Bill of Lading**,
**freight quotation** and **customs entry**, fingerprints them, and issues the Bill of Lading as an
**electronic, transferable title document on an Ethereum smart contract**. Carrier, exporter, bank, importer and
customs each act with their own key. The contract enforces the rules: one bill per invoice, only the holder
transfers, customs before release, release once. Anyone can then check a PDF: a forged or outdated copy fails.

Everything runs locally and offline. Gemini is optional; without a key a rule-based parser reads the documents.

**New to blockchains or shipping? Start with [docs/EXPLAINED_SIMPLY.md](docs/EXPLAINED_SIMPLY.md)**: it teaches
everything from zero (hashes, keys, blocks, smart contracts, Bills of Lading) and walks through one shipment step by step.

---

## Run it (Windows PowerShell)

```powershell
cd D:\Blockchain
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py                 # opens http://localhost:8000
```

Python 3.10 to 3.13. `.env` holds the settings (see `.env.example`): put a `GOOGLE_API_KEY` there to use Gemini,
or set `LLM_MODE=offline`. Run the tests with `python -m pytest -q` (16 tests: contract rules, agents, API).

macOS / Linux: `source .venv/bin/activate` instead of the `Activate.ps1` line.

**If pip says "Microsoft Visual C++ 14.0 or greater is required"** (for `safe-pysha3` / `pysha3`): something asked
for `eth-tester[py-evm]` or `eth-hash[pysha3]`. This requirements file avoids both; start from a fresh `.venv`
(`deactivate`, delete `.venv`, create it again) and install again. Every dependency has a prebuilt Windows wheel
for Python 3.10–3.13, so no compiler is needed.

## Saved demo runs (for presenting)

The folder ships with five prepared shipments and their chain, built offline with no AI calls, so the app opens
ready to present:

| Shipment | State | Show |
|---|---|---|
| SH-001 · INV-24017 robots | Issued → bank → importer → surrendered → cleared → **delivered**; 3 refused attempts | eBL history, Chain explorer, Verify (genuine + forged) |
| SH-002 · INV-24018 textiles | Issued, **amended to version 2**, endorsed to the bank | Docs (two versions), an outdated copy verifying as OUTDATED |
| SH-003 · INV-24019 appliances | Issued, still held by the exporter | Do the transfers **live** on the eBL screen |
| SH-004 · INV-24020 red flags | Risk HIGH, waiting in review | Review: what the risk agent caught |
| SH-005 · INV-24017 again | **Refused by the contract** (duplicate bill) | eBL: why a second bill cannot exist |

* Something went wrong mid-demo? **Chain → Restore the saved demo runs** puts all five back exactly as built.
* Rebuild them from scratch: stop the app, run `python scripts/build_demo.py`, start the app again.
* `python scripts/build_demo.py --restore` does the same as the Restore button, from the command line.

## Host it on Render

`render.yaml` in this folder is a Render **Blueprint**: it sets the build command, the start command
(`uvicorn main:app --host 0.0.0.0 --port $PORT`), Python 3.12, a health check on `/healthz`, offline AI and the
free plan.

1. Push this folder to GitHub (`.gitignore` keeps `.env`, `.venv`, `runs/` and `chain_data/` out;
   `demo/demo_snapshot.zip` and `render.yaml` go in).
2. On render.com: **New → Blueprint**, connect GitHub, choose the repository, then **Apply**.
3. When asked for `DEMO_PASSWORD`, type a password. Visitors then see a login box; any user name works.
4. Wait for the first deploy (a few minutes: it installs the Python packages). Your URL is shown at the top of
   the service page, like `https://cargoledger.onrender.com`.

Without the Blueprint, create a **Web Service** by hand: Language *Python 3*, Build Command
`pip install -r requirements.txt`, Start Command `uvicorn main:app --host 0.0.0.0 --port $PORT`, Instance type
*Free*, and add the environment variables `PYTHON_VERSION=3.12.8`, `LLM_MODE=offline`, `DEMO_AUTORESTORE=1`,
`DEMO_PASSWORD=<yours>`.

**How it behaves on Render's free plan**
* The service sleeps after 15 minutes without visitors and takes about a minute to wake. Open the URL early.
* Its disk is wiped whenever it sleeps, restarts or redeploys. The app then restores the five saved demo runs by
  itself, so it always comes back clean; anything done live lasts until the next sleep.
* It uses about 160 MB of the free plan's 512 MB of memory.
* AI is off (`LLM_MODE=offline`), so visitors cannot spend a Gemini quota, and scanned PDFs cannot be read there.
* Keep it at one instance: the chain and the shipments live in that one process.

| Variable | Value | Meaning |
|---|---|---|
| `DEMO_PASSWORD` | your choice | Password for every page (recommended for a public URL) |
| `LLM_MODE` | `offline` | `auto` would use Gemini when `GOOGLE_API_KEY` is set |
| `DEMO_AUTORESTORE` | `1` | Restore the saved runs when the app starts with no shipments |
| `MAX_UPLOAD_MB` | `15` (default) | Largest PDF a visitor may upload |

The same code also runs on Railway: it detects Railway, and `main.py` + `.python-version` let Railway's builder
start it with no config file; add `DEMO_PASSWORD` under the service's Variables.

## Five-minute demo

1. **New shipment → 01 Clean Robots.** The agents run (Agents view shows each step). Review shows the source PDF
   next to the extracted record; the dot beside each field says whether that value was found verbatim in the
   source. **Approve & issue eBL**.
2. **Docs.** The three PDFs, their SHA-256 fingerprints, and the Merkle tree whose root went on-chain.
3. **eBL.** Click a party to act as them. Try *Trade bank → Release cargo*: the contract refuses
   (“only the issuing carrier”). Then: exporter endorses to bank → bank endorses to importer → customs clears →
   importer surrenders → carrier releases. Each step is a signed transaction; the history is read back from chain.
4. **Verify → Forge a copy & verify.** A copy with the gross weight changed looks identical but is reported
   **TAMPERED**, with the changed line shown.
5. **New shipment → 05 Duplicate.** Same invoice, new buyer. The risk agent finds the bill already on-chain; even
   if you override, the contract refuses a second bill: double financing is blocked by code.
6. **Chain.** The block explorer: every block, who signed each transaction, decoded calls and events.

Other samples: **03** (no HS codes: the customs agent classifies them, one needs your confirmation),
**04** (screened consignee, dual-use goods, net > gross, under-declared total), and the three original project
samples (**Scenario_3** is a scan, read by OCR).

## Architecture

```mermaid
flowchart LR
  PDF[Invoice PDF] --> X[Extractor<br/>Gemini or parser<br/>+ evidence check]
  X --> V[Validator]
  V --> Q[Quoting]
  V --> C[Customs<br/>HS + duty]
  Q --> R[Risk<br/>screening + on-chain duplicate check]
  C --> R
  R --> H{{You: review & approve}}
  H --> D[Drafter<br/>deterministic PDFs]
  D --> N[Notary<br/>SHA-256 + Merkle root]
  N -->|issue| SC[(TradeLedger.sol)]
  SC <-->|transfer / clearCustoms / surrender / deliver| P[Carrier · Exporter · Bank · Importer · Customs]
```

* **Agents** (`cargoledger/agents/`) are LangGraph nodes. The analysis graph runs extract → validate →
  (quote ∥ customs) → risk and stops for the human. The release graph (draft → notarize) runs only from the
  reviewer's approval.
* **Smart contract** (`contracts/TradeLedger.sol`, Solidity 0.8.24) holds, per shipment: the Bill of Lading's
  SHA-256, the Merkle root of the whole document bundle, carrier / shipper / consignee / current holder, status,
  customs flag and version. Business rules are `require` statements; every change emits an event.
* **Chain client** (`cargoledger/chain/client.py`) signs each call with the acting party's private key,
  simulates it first (so a refused action costs nothing and shows the contract's reason), then sends it.
  By default the chain is a real EVM (py-evm) inside the server; signed transactions are journalled to
  `chain_data/journal.json` and replayed at start-up, so the chain survives restarts.
* **On-chain vs off-chain**: only hashes, addresses, status and the invoice reference go on-chain. Documents,
  prices and the agents' working stay in `runs/`.

### Use a separate blockchain node instead (optional)

Install Foundry and run `anvil` (or `npx hardhat node`) in another terminal, then set
`CHAIN_RPC_URL=http://127.0.0.1:8545` in `.env` and restart. The app funds the demo wallets from the node's dev
account and deploys the contract on first use.

## Project layout

```
contracts/TradeLedger.sol          the smart contract   (build/TradeLedger.json = compiled ABI + bytecode)
cargoledger/agents/                extractor, validator, quoting, customs, risk, drafter, notary
cargoledger/chain/client.py        wallets, signing, journal/replay, event history, block explorer
cargoledger/tools/                 PDF reading + OCR, offline parser, HS lookup, rates, screening, Merkle tree
cargoledger/graph.py               the two LangGraph workflows
cargoledger/workflow.py            review, approval, amendment, eBL actions, verification, forgery demo
web/server.py, web/static/         FastAPI + the single-page reviewer UI
main.py, render.yaml, .python-version   entry point and hosting config (Render; Railway also works)
data/                              HS reference table, rate sheet, port aliases, demo screening lists
samples/                           demo invoices (scripts/make_samples.py regenerates them)
tests/                             pytest suite
docs/EXPLAINED_SIMPLY.md           learn the whole project from scratch
docs/PRESENTATION_GUIDE.md         talk track and likely questions
```

Recompile the contract after editing it: `pip install py-solc-x`, then `python scripts/compile_contract.py`,
then reset the demo (Chain view) so the new bytecode is deployed.

## What changed from the original logistics-agent-ai

| Original | CargoLedger |
|---|---|
| Linear 5-node graph, every step needs Gemini | Parallel branches, human gate between two graphs; runs fully offline |
| LLM output trusted as is | Every value checked against the source text; Gemini cross-checked by an independent parser |
| HS lookup: first word `contains` over 20,000 synthetic rows | IDF-weighted match over a real HS reference table, confidence + alternatives, reviewer confirms weak matches |
| Duty: `0% if "84" in code else 5%` | Rate per code / heading / chapter from the table, per line |
| Quote: first CSV row whose name contains the port | Port aliases, container count or air chargeable weight, BAF/THC, minimum freight, transit time |
| No risk checks | Party screening, dual-use goods, valuation patterns, implausible weights, on-chain duplicate check |
| Streamlit page | Reviewer UI: source beside record, findings, agent trace, documents, eBL, verification, explorer |
| PDFs only | Deterministic PDFs anchored on-chain; title transfer, customs, release, amendment, tamper detection |

## Limits worth stating

The chain proves a document is unchanged since it was anchored, not that it was true: that is why the AI checks
and the human review come first. The demo runs one node and uses deterministic demo keys; a real deployment
would be a permissioned consortium chain with keys held by each organisation. Duty rates and screening lists are
illustrative, and all companies in the samples are fictional.
