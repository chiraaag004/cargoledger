# CargoLedger, explained from scratch

This guide assumes you know nothing about shipping or blockchains. Read it top to bottom once; after that, use the
section headings to jump back. Every idea is tied to the file in this folder where it lives, and the numbers come
from a real run of the demo.

**Contents**
1. The real-world problem (the story)
2. Shipping basics you need (10 words)
3. Blockchain from zero (hashes, keys, transactions, blocks, smart contracts, gas)
4. The whole system in one picture
5. Walking through one shipment, step by step (sample 01)
6. The smart contract, rule by rule
7. Proving a document is genuine (hashes + Merkle trees)
8. The other samples and what each one teaches
9. How the AI parts work, in plain words
10. The folders, in plain words
11. Why a blockchain here, and when it would be the wrong choice
12. Honest limits (say them before the professor does)
13. Check yourself (questions with answers)
14. Mini-glossary

---

## 1. The real-world problem (the story)

Huaxin Automation, a factory in Shanghai, sells four industrial robot arms to Pacific Assembly Systems in Los
Angeles for USD 90,200. The robots go into a container, onto a ship, and spend about 16 days at sea.

Five organisations are involved, and they do not fully trust each other:

| Who | What they want |
|---|---|
| **Exporter** (shipper, Huaxin) | To get paid. Often they want the money *before* the goods arrive. |
| **Carrier** (the shipping line, "Oceanic Lines") | To carry the container and hand it to the right person at the end. |
| **Bank** | Lends or pays against the goods. Wants security in case the buyer does not pay. |
| **Importer** (consignee, Pacific Assembly) | To receive the robots, and not pay for goods that do not exist. |
| **Customs** (destination country) | To check what is coming in and collect import duty. |

The paper that ties them together is the **Bill of Lading (B/L)**. The carrier issues it when the goods are loaded.
It does three jobs at once:

1. **Receipt**: "we received 8 crates, 4,860 kg, in good condition."
2. **Contract**: the terms on which the carrier transports them.
3. **Title**: *whoever holds the original B/L is entitled to the goods.* This is the important one. The B/L works
   like a car's registration papers: hand it over and you hand over ownership of the cargo.

Because the B/L *is* ownership, it gets passed around. A common route, under a **letter of credit (LC)**:

```
  Carrier ──issues──► Exporter ──hands over──► Bank ──hands over (once buyer pays)──► Importer ──presents──► Carrier
                      (gets paid by the bank)                                         (collects the robots)
```

On paper, this is slow and fragile:

- **Courier delays.** The paper B/L travels by courier, sometimes arriving after the ship. Cargo waits at the
  port and storage fees pile up.
- **Forgery.** Edit "4,860 kg" or change the consignee's name on a PDF and few people can tell.
- **Duplicates and double financing.** Print two "originals" and you can borrow against the same cargo at two
  banks. (In the 2014 Qingdao port scandal, the same metal stocks were pledged to several banks using duplicate
  warehouse receipts. That is the same trick with a different document.)
- **Manual data entry.** Before any of this, someone retypes the invoice into the B/L, a freight quote and a customs
  declaration. That is slow and error-prone.

**CargoLedger attacks both halves:**
- **AI agents** do the data entry and checking: they read the invoice, build a structured record, look up freight
  and duty, and flag risks. A human approves.
- **A blockchain** replaces the paper B/L with an **electronic B/L (eBL)**: a record that all five parties share,
  that nobody can secretly edit, and where only the current holder can pass on ownership.

---

## 2. Shipping basics you need (10 words)

- **Commercial invoice**: the seller's bill: who sells what to whom, quantities, prices.
- **Packing list**: the physical side: number of packages, weights, volume, marks painted on the crates.
- **Gross / net weight**: gross includes packaging, net is the goods alone. So net can never exceed gross.
- **CBM**: cubic metres of volume. A **20GP** container holds about 28 CBM; a **40HC** ("high cube") about 68 CBM.
- **POL / POD**: port of loading / port of discharge (Shanghai / Los Angeles).
- **Incoterms**: three-letter codes saying who pays for what. **FOB** (Free On Board): the seller pays until the
  goods are on the ship. **CIF** (Cost, Insurance, Freight): the seller pays freight and insurance to the
  destination port.
- **HS code**: the Harmonized System, a worldwide numbering of products. `8479.50` means "industrial robots";
  `6109.10` means "cotton T-shirts". The first 2 digits are the *chapter* (84 = machinery), the first 4 the
  *heading*. Each country attaches its own **duty rate** to each code, so getting the code right decides the tax.
- **Duty**: import tax = value × rate. Robots at 0%, T-shirts at 15%.
- **BAF / THC**: freight surcharges. BAF (bunker adjustment factor) covers fuel; THC (terminal handling charge) pays
  the port for moving the box.
- **Consignee / notify party**: who the goods are for, and who to phone when the ship arrives.

---

## 3. Blockchain from zero

You only need six ideas. Each one builds on the one before.

### 3.1 Hash: a fingerprint for data

A **hash function** turns any data (a word, a 50-page PDF) into a short, fixed-size fingerprint. CargoLedger uses
**SHA-256** for files (64 hex characters) and **keccak-256** (Ethereum's hash) inside the contract.

```
"hello"   → 2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824
"hello."  → completely different fingerprint
```

Three properties matter:
1. **Same input, same fingerprint, always.** Anyone can recompute it.
2. **Change one byte and the fingerprint changes completely.** You cannot "slightly" edit a document unnoticed.
3. **One-way.** You cannot rebuild the document from its fingerprint, and you cannot find a different document with
   the same fingerprint.

So: store the fingerprint of the genuine B/L somewhere nobody can change it, and you can test any PDF later: hash
it and compare. **The documents stay private; only fingerprints are shared.**

### 3.2 Keys and signatures: proving who you are

Each party has a **key pair**:
- a **private key**: a secret 256-bit number, like a password that never leaves its owner;
- a **public key** derived from it, which in turn gives an **address** like `0x8DFEe3cD9c…d5ec` (the party's
  account number, safe to share).

With the private key you **sign** a message. Anyone can check the signature against the address, but nobody can
produce it without the private key. A signature also covers the *exact* message: change one character and it is no
longer valid.

In CargoLedger each party has its own wallet (`cargoledger/chain/client.py`, `PARTIES`): admin, carrier, shipper,
bank, consignee, customs. When the bank endorses the B/L, the transaction is signed with the **bank's** private
key, so the contract knows for certain the bank did it.

### 3.3 Transactions: signed requests to change the shared record

A **transaction** says "I, address X, want to call function F with these inputs," and carries X's signature. For
example: *bank calls `transfer(shipment INV-24017, to: importer)`*. It also includes a **nonce** (a counter, so
the same transaction cannot be replayed twice) and a **gas** limit (see 3.6).

### 3.4 Blocks and the chain: a history nobody can quietly rewrite

Transactions are grouped into **blocks**. Each block records:
- its transactions,
- a timestamp,
- **the hash of the previous block** (its *parent hash*).

```
 Block 9                 Block 10                         Block 11
┌──────────────┐        ┌────────────────────────┐        ┌────────────────────────┐
│ grantRole    │◄───────│ parentHash = hash(#9)  │◄───────│ parentHash = hash(#10) │
│ (customs)    │        │ carrier: issue(…)      │        │ shipper: transfer(bank)│
└──────────────┘        └────────────────────────┘        └────────────────────────┘
```

Because each block contains the previous block's fingerprint, changing anything in block 10 changes its hash, so
block 11's parent hash no longer matches, and so on to the end. To rewrite history you would have to rebuild every
later block *and* convince every other copy of the chain to accept it. You can see this linking live in the app's
**Chain** view (`#11.parentHash = hash of #10`).

**Who keeps the chain?** On a real network, many independent computers (**nodes**) each keep a full copy and
re-check every block. They agree on the next block through a **consensus** rule. Public Ethereum uses *proof of
stake* (validators lock up money they lose if they cheat); a business consortium would use a simpler
*permissioned* rule (for example, two thirds of the known member nodes must sign each block). In this demo there is
**one** node, inside the app (see section 12).

### 3.5 Smart contracts: rules that run on the chain

Ethereum's nodes do more than store data. Each one runs the **EVM** (Ethereum Virtual Machine), a small computer
built into every node. A **smart contract** is a program stored on the chain at its own address, with its own
storage. When a transaction calls it, *every node runs the same code on the same data and must get the same
result.* That is why its rules are trusted: no single party can run a modified version.

CargoLedger's contract is `contracts/TradeLedger.sol`, written in **Solidity** (Ethereum's main language).
Two Solidity features do most of the work:

- `require(condition, "reason")`: if the condition is false, the whole transaction is **reverted**: nothing
  changes, and the caller gets the reason. Example: `require(msg.sender == b.holder, "only the current holder")`.
  `msg.sender` is the address that signed the transaction, so this check cannot be faked.
- `emit Event(...)`: writes a permanent log entry ("BillTransferred from shipper to bank"). The app reads these back
  to show the history.

The `.sol` file is compiled into **bytecode** (7,126 bytes of EVM instructions) and an **ABI** (the list of
functions and their inputs), both in `contracts/build/TradeLedger.json`. Deploying means sending the bytecode in a
transaction; the contract then lives at an address (here `0x9675808F…3B48`).

### 3.6 Gas: why every step has a price

Every EVM instruction costs **gas**. A transaction pays gas × gas price in the chain's currency (ETH). This stops
spam and infinite loops: you cannot make every node in the world compute forever for free. In the demo the ETH is
play money (each wallet starts with 100), but the gas numbers are real. From an actual run:

| Action | Gas used |
|---|---|
| Issue the bill (stores the bill, emits an event) | 233,971 |
| Exporter endorses to bank | 52,643 |
| Bank endorses to importer | 35,543 |
| Importer surrenders | 31,298 |
| Customs clears | 32,274 |
| Carrier releases | 31,172 |

Issuing costs most because it writes the most new storage. Writing to storage is the expensive part of the EVM,
which is one more reason to store **hashes, not PDFs**.

**Simulate first.** Before sending anything, the app runs the transaction as a dry run (`estimate_gas`). If a
`require` would fail, you get the contract's reason and nothing is sent, so no gas is spent. That is why a refused
action in the eBL view says *"refused by the contract … (simulated first, so nothing was spent)"*.

---

## 4. The whole system in one picture

```
   ┌──────────────────────── OFF-CHAIN (each party's own computer, folder runs/) ─────────────────────────┐
   │                                                                                                       │
   │  Invoice PDF ─► Extractor ─► Validator ─┬─► Quoting ─┐                                                │
   │                (AI or parser,           └─► Customs ─┴─► Risk ──► YOU review & approve                 │
   │                 + evidence check)                         (incl. a       │                             │
   │                                                            chain lookup) ▼                             │
   │                                                                   Drafter: B/L, quote, customs PDFs    │
   │                                                                          │                             │
   │                                                                   Notary: SHA-256 of each + Merkle root│
   └──────────────────────────────────────────────────────────────────────────┼─────────────────────────────┘
                                                                              │ issue(…) signed by the carrier
   ┌──────────────────────────── ON-CHAIN (shared by all parties) ────────────▼─────────────────────────────┐
   │  TradeLedger contract: per shipment → B/L fingerprint, bundle root, carrier, shipper, consignee,        │
   │  CURRENT HOLDER, status (Issued → Surrendered → Delivered), customs flag, version, event history         │
   │                                                                                                         │
   │   shipper ──transfer──► bank ──transfer──► importer ──surrender──► carrier ──deliver──► done            │
   │                                         customs ──clearCustoms──┘                                       │
   └─────────────────────────────────────────────────────────────────────────────────────────────────────────┘
                  ▲
   Verify: anyone hashes a PDF and asks the contract "is this the genuine one?"
```

Two kinds of trust, two technologies:
- **"Is the data right?"** is judged *before* anchoring, by agents and a human (off-chain).
- **"Has anything changed since, and who owns the goods now?"** is answered *after* anchoring, by the chain.

**What makes it agentic:** the agents are separate steps that each own one job and pass a shared state along. It is
built with **LangGraph** (`cargoledger/graph.py`), a library for wiring such steps into a graph. Quoting and customs
run **in parallel**, the risk agent waits for both, and nothing after it runs until a person approves. There are two
graphs with a **human gate** between them:

```
analysis graph:  extract ─► validate ─┬─► quote ───┐
                                      └─► customs ─┴─► risk ─► STOP (wait for a human)
release graph:   draft ─► notarize            (runs only when you click Approve)
```

---

## 5. Walking through one shipment, step by step (sample 01)

Start the app (`python run.py`), click **New shipment → 01 Clean Robots**. Here is everything that happens, and
where in the code.

### Step 1: Document reader (`tools/pdf_text.py`)
Opens the PDF and reads its text *with positions*, so it knows "4,860 kg" sits to the right of "Gross Weight:".
Rows are rebuilt from those positions. If a page has no text (a scan), it uses **OCR**: Gemini Vision if a key is
set, otherwise Tesseract if it is installed. Result: 23 text rows.

### Step 2: Extractor (`agents/extractor.py`)
Turns the text into the **shipment record** (`models.py`, `ShipmentRecord`): invoice number, parties, routing,
packing, goods lines.
- **With a Gemini key**: Gemini fills the record from a strict schema, and the rule-based parser
  (`tools/offline_parser.py`) reads the same page independently. Any field where they disagree is flagged.
- **Without a key**: the parser's record is used. No AI calls at all.
- **Evidence check** (both modes): every extracted value is searched for in the document text. Run result:
  *"39/39 values found verbatim in the document"*. In Review, the dot beside each field shows this: teal = found,
  amber = not found, yellow = edited by you.

Why bother? AI models sometimes produce plausible values that are not in the document. This check catches that
without trusting the model.

### Step 3: Validator (`agents/validator.py`)
Plain rules: required fields present, net ≤ gross, quantity × unit price = line total, lines add up to the declared
total, HS codes look like `NNNN.NN`. Sample 01 passes everything.

### Step 4a: Quoting (`agents/quoting.py`, `tools/rates.py`), in parallel with 4b
Finds the lane Shanghai → Los Angeles in `data/rates.csv` (base 1,800 USD per container, BAF 200, THC 75). The
invoice says `1 x 40HC`, and high-cube boxes carry a 15% premium:

```
Ocean freight 1 × 40HC: 1,800 × 1.15 = 2,070
BAF                                      200
THC                                       75
Total                              2,345 USD, 16 days transit
```

Port names are normalised first (`data/port_aliases.csv`: "JNPT" → Nhava Sheva). Air lanes charge by **chargeable
weight** = max(actual kg, CBM × 167).

### Step 4b: Customs (`agents/customs.py`, `tools/hs_lookup.py`)
All three lines already have HS codes, so it only looks up rates in `data/hs_reference.csv`:

```
Robot arms        8479.50   74,000 × 0%   =   0
Controllers       8537.10   12,800 × 2%   = 256
Cable harnesses   8544.42    3,400 × 3%   = 102
Total duty                                  358 USD (0.4% effective)
```

(Sample 03 shows the interesting case, where codes are missing. See section 9.)

### Step 5: Risk (`agents/risk.py`, `tools/screening.py`)
Checks the parties against a screening list, flags dual-use goods (radar, 5-axis machine tools), suspicious
valuation (declared total far below the lines; machinery declared impossibly light), and **asks the blockchain
whether a bill already exists for INV-24017**. None does → **risk LOW**.

### Step 6: You (Review screen)
The source PDF sits beside the record. You can edit any field; saving re-runs the rule agents instantly. If there
are critical findings you can still release, but only by writing an override reason, which goes into the audit
trail. Click **Approve & issue eBL on-chain**.

### Step 7: Drafter (`agents/drafter.py`)
Draws the Bill of Lading, freight quote and customs entry as PDFs. They are made **deterministic** (ReportLab's
`invariant=1`: no hidden timestamp or random ID inside the file), so the same data always gives the same bytes, and
therefore the same fingerprint.

### Step 8: Notary (`agents/notary.py`)
1. SHA-256 of each PDF, plus SHA-256 of the approved record as canonical JSON. That gives 4 **leaves**.
2. Builds a **Merkle tree** over them (section 7). Its **root** is one 32-byte value that commits to all four.
3. The carrier's wallet signs and sends
   `issue(shipmentId, "INV-24017", bolHash, bundleRoot, shipperAddress, consigneeAddress)`.

`shipmentId` = keccak-256 of the invoice number, so the same invoice always maps to the same on-chain slot. That is
what makes duplicates detectable. Result: mined in **block 10**, 233,971 gas.

### Step 9: Title moves (eBL screen)
Click a party to act as them; each button signs with *that* party's key.
- **Try something illegal first.** Act as the bank, click *Release the cargo* → refused: *"only the issuing
  carrier"*.
- Exporter endorses to bank (block 11) → bank endorses to importer (block 12) → importer surrenders (13) → customs
  clears (14) → carrier releases (15).

The six-step progress bar at the top and the history list are read back from the contract's events, not from the
app's own files.

### Step 10: Verify
- *Verify this shipment's issued Bill of Lading* → **AUTHENTIC** (the hash matches the chain, and the Merkle proof
  checks out on-chain).
- *Forge a copy & verify* → the app redraws the B/L with the gross weight raised 20% (4,860 → 5,832 kg). It looks
  identical, but the verdict is **TAMPERED**, with the changed line shown next to the genuine one.

---

## 6. The smart contract, rule by rule (`contracts/TradeLedger.sol`)

What it stores for each shipment (`struct Bill`):

| Field | Meaning |
|---|---|
| `bolHash` | SHA-256 of the B/L PDF |
| `bundleRoot` | Merkle root of all the shipment's documents |
| `carrier`, `shipper`, `consignee` | addresses of the issuer, first holder, and the only party allowed to take delivery |
| `holder` | **current owner of the goods** |
| `status` | `Issued` → `Surrendered` → `Delivered` |
| `customsCleared` | true once customs records clearance |
| `version`, `transfers` | amendment count and endorsement count |

The functions and the rules inside them:

| Function | Who may call it | Rule enforced (a `require`) | Fraud or mistake it stops |
|---|---|---|---|
| `grantRole` | admin only | register which wallets are carriers / customs | random wallets pretending to be a carrier |
| `issue` | a registered carrier | **one bill per shipment id**; hashes not empty | duplicate B/Ls, double financing |
| `amend` | the issuing carrier | only while the **exporter still holds** the bill | swapping a document after the bank paid against it |
| `transfer` | the current holder | bill still active; new holder ≠ current | anyone else moving title |
| `clearCustoms` | customs only | not already cleared or delivered | carrier clearing its own cargo |
| `surrender` | the current holder | holder must be the **named consignee** | a bank or stranger claiming the cargo |
| `deliver` | the issuing carrier | surrendered **and** customs cleared; only once | releasing twice, releasing before clearance |
| `verifyBol`, `verifyDocument` | anyone (read-only, free) | compare a hash / Merkle proof with what is stored | forged and outdated documents |

Every change emits an event (`BillIssued`, `BillAmended`, `BillTransferred`, `CustomsCleared`, `BillSurrendered`,
`GoodsDelivered`). Events are append-only. When the carrier amends a document, the old fingerprint is **not
erased**: it stays in the history, and a PDF of the old version verifies as **OUTDATED**.

---

## 7. Proving a document is genuine (hashes + Merkle trees)

Each shipment has four documents. Storing four hashes on-chain would work, but a **Merkle tree** lets one value
stand for all of them:

```
                         ROOT  = H( A , B )                ← the only thing stored on-chain
                     ┌──────────┴──────────┐
              A = H(L1, L2)           B = H(L3, L4)
              ┌─────┴─────┐           ┌─────┴─────┐
        L1 = B/L     L2 = Quote   L3 = Customs   L4 = Data record
       (SHA-256 of each file)
```

(`H` = keccak-256 of the two child hashes, smaller one first.)

**To prove the Quote is genuine** you need only the Quote itself plus two "sibling" hashes: L1 and B. The checker
computes `H(L1, hash(Quote))` = A, then `H(A, B)`, and compares with the root stored on-chain. Those siblings are the
**Merkle proof**. The contract does this check itself in `verifyDocument`, a short loop at the end of the contract. In the **Docs** view,
yellow marks the path from the selected document to the root and blue marks its proof.

Why it matters: one 32-byte value commits any number of documents, and you can prove one document without showing
the others. That is useful when the quote holds prices you do not want a customs officer to see.

**The four verdicts** (`workflow.py`, `verify_bytes`):

| Verdict | What happened |
|---|---|
| **AUTHENTIC** | Fingerprint found, Merkle proof verified *by the contract* against the current root |
| **OUTDATED** | It *was* genuine (version 1), but the carrier has since amended the bill; the chain's root moved on |
| **TAMPERED** | The PDF says it belongs to INV-24017, but its fingerprint matches nothing that was anchored |
| **NOT ANCHORED** | Never registered and claims no known shipment |

The app's own files only *supply* the proof. The verdict comes from the contract. If someone edited the local
manifest, the on-chain check would still fail.

---

## 8. The other samples and what each one teaches

| Sample | What happens | Lesson |
|---|---|---|
| **02 High-duty textiles** | Cotton T-shirts, shirts, towels: duty 12–15% per line | Duty depends entirely on the HS code |
| **03 Missing HS codes** | Customs agent classifies 4 lines: espresso machines → 8516.71 (71%, *confirm*), cookware → 7323.93, LED lamps → 8539.52, pumps → 8413.70 | Weak AI/rule guesses go to the human with alternatives, not silently into the document |
| **04 Red flags** | Consignee on the (fictional) screening list, dual-use radar and CNC machine, net 2,300 > gross 1,950 kg, total declared 13% below the lines → risk HIGH | You can release only with a written override reason |
| **05 Duplicate INV-24017** | Same invoice, new buyer in Miami. The risk agent finds the bill on-chain. Override anyway → **refused by the contract: "bill already issued for this shipment"** | A rule in code no single party controls: even the operator of this app cannot get round it |
| **Scenario 1–3** (from your original project) | 2.4 kg declared for two robot arms is flagged as implausible; shoes have no HS code (rubber or leather? genuinely ambiguous); Scenario 3 is a scan read by OCR | Real-world mess |

---

## 9. How the AI parts work, in plain words

**Extraction (Gemini, optional).** Gemini receives the document text and a *schema*: a form with named, typed
fields ("gross_weight_kg: number"). It must fill that form, not write free text. Then the code double-checks it
(evidence check + independent parser). The motto, as in SafetyTrace: **the AI proposes, the code checks, the human
decides.**

**HS classification without AI (`tools/hs_lookup.py`).** Each entry in the reference table has a description and
keywords. To classify "Espresso coffee machines":
1. Split into words, drop filler ("of", "and"), trim plurals: `espresso, coffee, machine`.
2. Score each table entry by the words it shares, weighting **rare words more** than common ones (IDF: "espresso"
   appears in one entry, so it is strong evidence; "machine" appears in many, so it is weak).
3. Confidence = how strong the best match is *and* how far ahead it is of the runner-up. Coffee beans (0901.21)
   also share "coffee", so the margin is small → 71% → marked **confirm** for the human, with the alternatives as
   clickable chips. With a Gemini key, the model may re-rank the top candidates, but it can only choose a code that
   exists in the table.

**Risk scoring.** Any critical finding → HIGH; any warning → MEDIUM; none → LOW.

**Offline mode.** With no key, or with `LLM_MODE=offline`, nothing calls a model. The demo then behaves exactly the
same every time, which is the safer choice in front of an audience.

---

## 10. The folders, in plain words

```
contracts/            the smart contract (.sol) and its compiled form (build/TradeLedger.json)
cargoledger/
  agents/             one file per agent: extractor, validator, quoting, customs, risk, drafter, notary
  chain/client.py     the wallets; signs, simulates and sends transactions; reads bills, events and blocks
  tools/              helpers: PDF reading + OCR, the offline parser, HS lookup, freight rates, screening, Merkle tree
  graph.py            wires the agents into the two LangGraph workflows
  workflow.py         what the buttons do: run, save edits, approve, amend, eBL actions, verify, forge
  store.py            saves each shipment in runs/SH-001/ (source PDF, generated PDFs, state.json)
  models.py           the shape of the shipment record
  config.py           settings read from .env
web/server.py         the web server (FastAPI): turns button clicks into calls to workflow.py
web/static/           the page itself: index.html, style.css, app.js
data/                 HS table, freight rates, port aliases, screening lists (all demo data)
samples/              invoices to try
tests/                16 automated tests (python -m pytest -q)
runs/, chain_data/    created when you use the app: your shipments, and the chain's journal
```

**Where does the blockchain actually run?** By default, a real EVM (the `py-evm` library) runs inside the server
process. Every signed transaction is also appended to `chain_data/journal.json`. On restart the app starts an
empty chain and **replays** those transactions in order, which rebuilds exactly the same state. A real node joining
a network syncs the same way, by re-executing the blocks it receives. To use a separate node instead, run Anvil
(`anvil`) and set `CHAIN_RPC_URL=http://127.0.0.1:8545` in `.env`; nothing else changes.

**Starting over.** The **Chain** view's *Delete all shipments and start a new chain* wipes `runs/` and the journal.

---

## 11. Why a blockchain here, and when it would be the wrong choice

A blockchain is slow and awkward compared with a normal database. It is only worth it when **all** of these hold:

1. **Several organisations** must write to the same record.
2. They **do not trust each other** (or any one of them) to run it.
3. The rules can be written as code.
4. A history that cannot be rewritten has real value.

Shipping title meets all four: carrier, exporter, bank, importer and customs all act on the bill. A bank that paid
against a B/L does not want the carrier able to edit it; the importer does not want the exporter able to pledge it
twice. Each "who may do what" rule is a `require` line.

**When it would be the wrong choice:** if one trusted operator existed that everyone accepted (say, a government
registry), a signed append-only database would be simpler, cheaper and faster. That is the strongest counter-argument;
say it yourself before you are asked.

**A real-world caution.** TradeLens, a shipping blockchain built by IBM and Maersk, shut down in early 2023. The
technology worked; the problem was adoption. Competing carriers were reluctant to join a platform led by a rival.
So who governs the network matters as much as the code. Industry bodies such as the DCSA now publish neutral eBL
standards for this reason.

---

## 12. Honest limits (say them before the professor does)

1. **Garbage in, garbage out (the "oracle problem").** The chain proves a document has not changed since it was
   anchored. It cannot prove the document was true, or that the crates really contain robots. That is why the
   checks and human approval come *before* anchoring.
2. **One node.** The demo chain runs on one laptop, so it is not decentralised. The contract and client are standard
   Ethereum; in production they would run on a permissioned consortium chain (for example Hyperledger Besu) operated
   by the participants.
3. **Demo keys.** The wallets come from fixed seeds so the chain can be rebuilt. Real organisations would keep their
   keys in hardware security modules; a lost or stolen key is a real risk.
4. **Law.** An electronic B/L only replaces paper where the law recognises it. UNCITRAL's Model Law on Electronic
   Transferable Records provides the template, and the UK adopted it in the Electronic Trade Documents Act 2023.
5. **Privacy.** The invoice number is on-chain in clear text; it could be hashed too. Prices and names never go
   on-chain.
6. **Demo data.** Duty rates, freight rates and screening lists are illustrative; all companies are fictional.
7. **Shared demo wallets.** Every shipment uses the same six wallets; real parties would register their own.

---

## 13. Check yourself (questions with answers)

**Q1. Why do we store the hash of the B/L on-chain and not the PDF?**
Storage on-chain is expensive (every node stores it forever) and public to all members. A 32-byte hash proves the
file's integrity without revealing prices or names.

**Q2. The bank tries to release the cargo. What exactly stops it?**
`deliver()` contains `require(msg.sender == b.carrier, "only the issuing carrier")`. `msg.sender` comes from the
bank's signature, which it cannot fake, so the call reverts on every node.

**Q3. A fraudster prints a second B/L for INV-24017 and asks a carrier to issue it. What happens?**
`issue()` requires `bills[id].status == None`; the id is keccak-256 of the invoice number, which already has a
bill, so it reverts with "bill already issued for this shipment". Sample 05 shows this.

**Q4. Someone edits the gross weight in the PDF. How is it caught?**
Its SHA-256 changes completely, so it matches neither the on-chain `bolHash` nor any Merkle leaf. The verdict is
TAMPERED.

**Q5. Why can the carrier amend before the bank holds the bill, but not after?**
Before negotiation, only the carrier and exporter rely on it, so correcting a typo hurts nobody. After the bank has
paid against version 1, swapping the document would cheat the bank. The rule is
`require(b.holder == b.shipper, "bill already negotiated")`.

**Q6. What is a Merkle proof, in one sentence?**
The few sibling hashes needed to recompute the root from one document, so you can prove that document belongs to
the committed bundle without revealing the others.

**Q7. If the app's folder `runs/` were edited by an attacker, could they make a fake PDF verify as authentic?**
No. The local manifest only supplies a proof; the contract recomputes it against the root it stores, and that root
cannot be changed without the carrier's key and a new transaction recorded in the history.

**Q8. What does "simulate first" save you?**
A refused action is caught by a dry run (`estimate_gas`) before anything is broadcast, so no gas is spent and the
contract's exact reason is shown.

**Q9. Why are the generated PDFs deterministic?**
So the same approved data always produces the same bytes and fingerprint. Otherwise regenerating a document would
look like tampering.

**Q10. When would you *not* use a blockchain for this?**
When one party is trusted by all to run the record. Then a signed append-only database does the job more cheaply.

---

## 14. Mini-glossary

- **ABI**: the list of a contract's functions and inputs, used to encode calls.
- **Address**: a public account identifier derived from a public key (`0x…`, 20 bytes).
- **Block**: a batch of transactions plus a timestamp and the previous block's hash.
- **Consensus**: the rule by which independent nodes agree on the next block.
- **Consignee**: the party the goods are shipped to.
- **Customs entry**: the declaration of imported goods, their HS codes, values and duty.
- **eBL**: electronic Bill of Lading.
- **Endorse**: pass a bill of lading (and so title to the goods) to the next holder.
- **Event / log**: a permanent record a contract emits; cheap to write and easy to search.
- **EVM**: Ethereum Virtual Machine, the computer inside every Ethereum node that runs contracts.
- **Gas**: the unit of computation cost on Ethereum.
- **Hash (SHA-256, keccak-256)**: a fixed-size fingerprint of data; changes completely if the data changes.
- **HS code**: Harmonized System product code that decides the duty rate.
- **Incoterms**: standard trade terms (FOB, CIF…) that split costs and risk between seller and buyer.
- **Journal replay**: rebuilding the chain by re-executing saved signed transactions in order.
- **LangGraph**: the library that wires the agents into a graph with parallel branches.
- **Letter of credit (LC)**: a bank's promise to pay the exporter when the right documents (including the B/L) are
  presented.
- **Merkle tree / root / proof**: a hash tree; its root commits all leaves; a proof is the siblings along one path.
- **msg.sender**: inside a contract, the address that signed the current transaction.
- **Nonce**: a per-account counter that stops the same transaction being replayed.
- **Node**: a computer that keeps a copy of the chain and re-executes its transactions.
- **Oracle problem**: a chain can only guarantee what happens on it, not that off-chain data is true.
- **Permissioned chain**: a blockchain where only known, approved organisations run nodes.
- **Private / public key**: the secret used to sign / the value used to check signatures.
- **require / revert**: Solidity's check; if it fails, the whole transaction is undone.
- **Smart contract**: a program stored on a blockchain whose rules every node executes identically.
- **Solidity**: the main language for Ethereum smart contracts.
- **Title**: legal ownership of the goods; the B/L carries it.
