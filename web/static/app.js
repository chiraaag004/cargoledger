/* CargoLedger reviewer UI: plain JS, no build step. Talks to web/server.py. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clone = (o) => JSON.parse(JSON.stringify(o ?? null));
const num = (v, d = 2) => (v === null || v === undefined || v === "" || isNaN(v)) ? "—" : Number(v).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
const short = (h, a = 6, b = 4) => h ? (String(h).length > a + b + 3 ? `${String(h).slice(0, a + 2)}…${String(h).slice(-b)}` : h) : "—";
const tm = (ts) => ts ? new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) : "";
const dt = (ts) => ts ? new Date(ts * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
const store = { get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { } } };

let META = null, LIST = [], CUR = null, FORM = null, DIRTY = false, VIEW = "review", POLL = null;
let ACTING = "shipper", DOC_SEL = "bill_of_lading", SRC_MODE = "pdf", VERIFY = null, CHAIN = null, BUSY = false;

const SAMPLE_INFO = {
  "01": "Clean shipment. Everything checks out: approve, issue the eBL, then walk it shipper → bank → buyer → customs → delivery.",
  "02": "High-duty textiles. The customs agent applies 12–15% duty lines.",
  "03": "No HS codes on the invoice. The customs agent classifies four items; one needs your confirmation.",
  "04": "Red flags: screened consignee, dual-use goods, net weight above gross, under-declared total.",
  "05": "Same invoice as 01, new buyer. After 01 is issued, the risk agent finds the bill on-chain and the contract refuses a second one.",
  "Scenario_1": "Original project sample: 2.4 kg declared for two industrial robot arms.",
  "Scenario_2": "Original project sample: shoes without an HS code (rubber or leather? ambiguous).",
  "Scenario_3": "Original project sample: a scanned image, read by OCR.",
};
const EVENT_TXT = {
  BillIssued: "Bill issued", BillAmended: "Bill amended", BillTransferred: "Title transferred",
  CustomsCleared: "Customs cleared", BillSurrendered: "Bill surrendered", GoodsDelivered: "Cargo released",
};
const KIND_VAR = { ai: "var(--c-ai)", rule: "var(--c-rule)", chain: "var(--c-chain)", human: "var(--c-human)" };

/* ------------------------------------------------------------------ api */
async function api(path, opts = {}) {
  const o = { ...opts };
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers = { "Content-Type": "application/json" }; delete o.json; }
  const r = await fetch(path, o);
  let data = null;
  try { data = await r.json(); } catch { }
  if (!r.ok) throw new Error((data && (data.detail || data.error)) || `${r.status} ${r.statusText}`);
  return data;
}
function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg; t.className = `toast on ${kind}`;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.className = "toast"), kind === "bad" ? 6000 : 3200);
}
const who = () => ($("#who").value || "Reviewer").trim();
const party = (role) => (META?.parties || []).find((p) => p.role === role) || { name: role, role };

/* ------------------------------------------------------------------ boot */
async function boot() {
  const theme = store.get("cl-theme", "dark");
  document.documentElement.dataset.theme = theme;
  $("#themeBtn").textContent = theme === "light" ? "Dark" : "Light";
  $("#who").value = store.get("cl-who", "Reviewer");
  $("#who").addEventListener("change", () => store.set("cl-who", who()));
  $("#themeBtn").onclick = () => {
    const t = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = t; store.set("cl-theme", t);
    $("#themeBtn").textContent = t === "light" ? "Dark" : "Light";
  };
  $$("#rail button").forEach((b) => (b.onclick = () => go(b.dataset.v)));
  $("#newBtn").onclick = openNew;
  $("#rerunBtn").onclick = rerun;
  $("#shipSel").onchange = (e) => open(e.target.value);
  $("#fileIn").onchange = (e) => e.target.files[0] && upload(e.target.files[0]);
  try { META = await api("/api/meta"); } catch (e) { $("#main").innerHTML = `<div class="empty"><h2>Server not reachable</h2>${esc(e.message)}</div>`; return; }
  renderModes();
  await refreshList();
  if (LIST.length) await open(LIST[LIST.length - 1].id); else render();
}

function renderModes() {
  const c = META.chain || {};
  $("#modes").innerHTML = `<span title="How documents are read">${esc(META.llm_on ? "AI: Gemini" : "AI: offline")}</span>` +
    `<span title="${esc(c.error || `${c.mode}; chain id ${c.chain_id}; contract ${c.contract}`)}">${esc(c.error ? "Chain: unavailable" : "Chain: " + (c.mode || "").split(" (")[0])}</span>`;
}

async function refreshList() {
  LIST = await api("/api/shipments");
  const sel = $("#shipSel");
  sel.innerHTML = LIST.length ? LIST.map((s) => `<option value="${esc(s.id)}">${esc(s.id)} · ${esc(s.invoice || s.source_name)} · ${esc(s.status)}</option>`).join("")
    : `<option value="">No shipments yet</option>`;
  if (CUR) sel.value = CUR.id;
}

async function open(id) {
  if (!id) return;
  if (DIRTY && CUR && id !== CUR.id && !window.confirm("Discard unsaved changes to the record?")) { $("#shipSel").value = CUR.id; return; }
  CUR = await api(`/api/shipments/${id}`);
  FORM = clone(CUR.record); DIRTY = false; VERIFY = null;
  $("#shipSel").value = id;
  render(); schedulePoll();
}

function setCur(view) {
  const keepForm = DIRTY;
  CUR = view;
  if (!keepForm) FORM = clone(CUR.record);
  render(); schedulePoll(); refreshList();
}

function schedulePoll() {
  clearTimeout(POLL);
  if (CUR && (CUR.status === "analysing" || CUR.status === "new")) {
    POLL = setTimeout(async () => {
      const was = CUR.status;
      try { CUR = await api(`/api/shipments/${CUR.id}`); } catch { }
      if (!DIRTY) FORM = clone(CUR.record);
      if (was !== CUR.status) { refreshList(); if (CUR.status === "review") toast("Agents finished: review the record.", "ok"); if (CUR.status === "failed") toast(CUR.error || "Agents failed", "bad"); }
      render(); schedulePoll();
    }, 600);
  }
}

function go(v) {
  VIEW = v;
  $$("#rail button").forEach((b) => b.classList.toggle("on", b.dataset.v === v));
  if (v === "chain") loadChain();
  render();
}

/* ------------------------------------------------------------------ new shipment */
function openNew() {
  $("#sampleList").innerHTML = (META.samples || []).map((s) => {
    const key = Object.keys(SAMPLE_INFO).find((k) => s.startsWith(k));
    return `<button type="button" class="sample" data-s="${esc(s)}"><b>${esc(s.replace(/\.pdf$/, "").replace(/_/g, " "))}</b><span>${esc(SAMPLE_INFO[key] || "")}</span></button>`;
  }).join("");
  $$("#sampleList .sample").forEach((b) => (b.onclick = () => startSample(b.dataset.s)));
  $("#newDlg").showModal();
}
async function startSample(name) {
  $("#newDlg").close();
  try { const r = await api(`/api/shipments?sample=${encodeURIComponent(name)}`, { method: "POST" }); await refreshList(); DIRTY = false; await open(r.id); go("review"); }
  catch (e) { toast(e.message, "bad"); }
}
async function upload(file) {
  $("#newDlg").close();
  const fd = new FormData(); fd.append("file", file);
  try { const r = await api("/api/shipments", { method: "POST", body: fd }); await refreshList(); DIRTY = false; await open(r.id); go("review"); }
  catch (e) { toast(e.message, "bad"); }
  $("#fileIn").value = "";
}
async function rerun() {
  if (!CUR) return;
  if (CUR.anchor && CUR.anchor.ok) { toast("This shipment is already issued on-chain; upload it again as a new shipment instead.", "bad"); return; }
  try { DIRTY = false; setCur(await api(`/api/shipments/${CUR.id}/rerun`, { method: "POST" })); } catch (e) { toast(e.message, "bad"); }
}

/* ------------------------------------------------------------------ chrome */
function render() {
  renderFacts(); renderStrip();
  $("#rerunBtn").disabled = !CUR;
  const main = $("#main");
  if (VIEW === "how") { main.innerHTML = viewHow(); return; }
  if (VIEW === "chain") { main.innerHTML = viewChain(); bindChain(); return; }
  if (!CUR) {
    main.innerHTML = `<div class="empty"><h2>No shipment open</h2><p>Start with <b>New shipment</b>: pick a demo invoice or upload one. The agents read it, you review it, and the approved Bill of Lading is issued on the blockchain.</p><button class="btn primary" onclick="openNew()">New shipment</button></div>`;
    return;
  }
  const v = { review: viewReview, agents: viewAgents, docs: viewDocs, ebl: viewEbl, verify: viewVerify }[VIEW] || viewReview;
  const scrolls = $$(".pb", main).map((p) => p.scrollTop);
  main.innerHTML = v();
  $$(".pb", main).forEach((p, i) => (p.scrollTop = scrolls[i] || 0));
  ({ review: bindReview, docs: bindDocs, ebl: bindEbl, verify: bindVerify, agents: () => { } }[VIEW] || (() => { }))();
}

function renderFacts() {
  const f = [];
  if (CUR) {
    const opt = [...$("#shipSel").options].find((o) => o.value === CUR.id);
    if (opt) opt.textContent = `${CUR.id} · ${CUR.record?.invoice_number || CUR.source_name} · ${CUR.status}`;
    const r = CUR.record || {};
    if (r.invoice_number) f.push(`<span class="fact"><i>Invoice</i>${esc(r.invoice_number)}</span>`);
    if (r.routing?.pol || r.routing?.pod) f.push(`<span class="fact"><i>Route</i>${esc(r.routing.pol || "?")} → ${esc(r.routing.pod || "?")}</span>`);
    if (CUR.risk) f.push(`<span class="fact ${{ LOW: "ok", MEDIUM: "warn", HIGH: "bad" }[CUR.risk.level]}"><i>Risk</i>${esc(CUR.risk.level)}</span>`);
    const st = { new: "queued", analysing: "agents working", review: "awaiting review", anchored: "issued on-chain", blocked: "refused by contract", failed: "failed" }[CUR.status];
    f.push(`<span class="fact ${CUR.status === "anchored" ? "ok" : CUR.status === "blocked" || CUR.status === "failed" ? "bad" : ""}"><i>Status</i>${esc(st)}</span>`);
    if (CUR.bill) f.push(`<span class="fact ok"><i>Holder</i>${esc(party(CUR.bill.holder_role).name)} · ${esc(CUR.bill.status)}</span>`);
  }
  $("#facts").innerHTML = f.join("");
}

function todos() {
  if (!CUR) return [];
  const t = [];
  if (CUR.status === "failed") t.push({ c: "bad", b: "!", txt: "Agents failed: " + (CUR.error || ""), v: "agents" });
  if (CUR.status === "review" || CUR.status === "blocked") {
    if (CUR.criticals) t.push({ c: "bad", b: CUR.criticals, txt: "critical finding(s) to decide", v: "review" });
    const hs = (CUR.customs?.lines || []).filter((l) => l.needs_review).length;
    if (hs) t.push({ b: hs, txt: "HS code(s) to confirm", v: "review" });
    const unv = (CUR.extraction?.unverified || []).length;
    if (unv) t.push({ b: unv, txt: "value(s) not found in the source", v: "review" });
    if (CUR.status === "blocked") t.push({ c: "bad", b: "✕", txt: "Contract refused: " + (CUR.anchor?.error || ""), v: "ebl" });
    else t.push({ b: "→", txt: "Approve & issue the eBL", v: "review" });
  }
  if (CUR.status === "anchored") {
    if (CUR.dirty) t.push({ b: "!", txt: "Record changed after issue: amend or discard", v: "review" });
    const b = CUR.bill;
    if (b) {
      let next = "";
      if (b.status === "Issued" && b.holder_role === "shipper") next = "Exporter endorses the bill to the bank";
      else if (b.status === "Issued" && b.holder_role === "bank") next = "Bank endorses the bill to the importer";
      else if (b.status === "Issued" && b.holder_role === "consignee" && !b.customs_cleared) next = "Customs records clearance";
      else if (b.status === "Issued" && b.holder_role === "consignee") next = "Importer surrenders the bill";
      else if (b.status === "Surrendered" && !b.customs_cleared) next = "Customs records clearance";
      else if (b.status === "Surrendered") next = "Carrier releases the cargo";
      if (next) t.push({ b: "→", txt: "Next on the eBL: " + next, v: "ebl" });
      if (b.status === "Delivered") t.push({ c: "ok", b: "✓", txt: "Cargo delivered: the bill's life is complete", v: "ebl" });
    }
    t.push({ b: "✓", txt: "Try a forged copy in Verify", v: "verify" });
  }
  return t;
}

function renderStrip() {
  const s = $("#strip");
  if (!CUR) { s.innerHTML = ""; return; }
  if (CUR.status === "analysing" || CUR.status === "new") {
    const done = (CUR.trace || []).map((x) => x.agent).join(" · ");
    s.innerHTML = `<span class="spin"></span><span class="lbl">Agents working${CUR.live ? ": " + esc(CUR.live) : ""}</span><span class="lbl faint">${esc(done)}</span>`;
    return;
  }
  const t = todos();
  s.innerHTML = t.length ? `<span class="lbl">To do</span>` + t.map((x, i) => `<button class="task ${x.c || ""}" data-i="${i}"><b>${esc(x.b)}</b>${esc(x.txt)}</button>`).join("") : "";
  $$(".task", s).forEach((b) => (b.onclick = () => go(t[+b.dataset.i].v)));
}

/* ------------------------------------------------------------------ review */
const GROUPS = [
  ["References", [["invoice_number", "Invoice no."], ["invoice_date", "Invoice date"], ["incoterms", "Incoterms"], ["currency", "Currency"], ["total_invoice_value", "Declared total", "num"]]],
  ["Parties", [["shipper", "Shipper / exporter", "area"], ["consignee", "Consignee / importer", "area"], ["notify_party", "Notify party"]]],
  ["Routing", [["routing.pol", "Port of loading"], ["routing.pod", "Port of discharge"], ["routing.place_of_receipt", "Place of receipt"], ["routing.place_of_delivery", "Place of delivery"], ["routing.vessel", "Vessel / voyage"], ["routing.container_type", "Container"], ["routing.freight_terms", "Freight terms"]]],
  ["Packing", [["packing.package_count", "Packages", "num"], ["packing.package_type", "Package type"], ["packing.gross_weight_kg", "Gross weight (kg)", "num"], ["packing.net_weight_kg", "Net weight (kg)", "num"], ["packing.volume_cbm", "Volume (m³)", "num"], ["packing.marks", "Marks & numbers"]]],
];
const LINE_COLS = [["description", "Description", ""], ["hs_code", "HS code", ""], ["country_of_origin", "Origin", ""], ["quantity", "Qty", "num"], ["unit_price", "Unit price", "num"], ["total_value", "Line total", "num"]];

function getPath(o, p) { return p.split(".").reduce((a, k) => (a == null ? a : a[k]), o); }
function setPath(o, p, v) { const ks = p.split("."); const last = ks.pop(); let a = o; for (const k of ks) a = a[k]; a[last] = v; }
function evDot(p) {
  const e = CUR.extraction?.evidence?.[p];
  const edited = (CUR.edits || []).some((x) => x.field === p);
  if (edited || e === "human") return `<span class="ev h" title="Edited by a person"></span>`;
  if (e === true) return `<span class="ev y" title="Found verbatim in the source document"></span>`;
  if (e === false) return `<span class="ev n" title="Not found in the source document: check it"></span>`;
  return `<span class="ev" title="Empty"></span>`;
}
function flagFor(p) {
  const all = [...(CUR.validation || []), ...(CUR.risk?.findings || [])].filter((f) => f.field === p);
  if (!all.length) return "";
  return all.some((f) => f.severity === "critical") ? "flag crit" : "flag";
}
function fieldHtml([p, label, kind]) {
  const v = getPath(FORM, p);
  const orig = getPath(CUR.record, p);
  const ch = JSON.stringify(v ?? null) !== JSON.stringify(orig ?? null) ? "changed" : "";
  const val = v == null ? "" : v;
  const inp = kind === "area"
    ? `<textarea data-p="${p}" rows="2" class="${ch}">${esc(val)}</textarea>`
    : `<input data-p="${p}" data-k="${kind || ""}" value="${esc(val)}" class="${ch}" ${kind === "num" ? 'inputmode="decimal"' : ""}>`;
  return `<div class="f ${kind === "area" ? "wide" : ""} ${flagFor(p)}"><label>${evDot(p)}${esc(label)}</label>${inp}</div>`;
}
function evClass(p) {
  const e = CUR.extraction?.evidence?.[p];
  if ((CUR.edits || []).some((x) => x.field === p) || e === "human") return "evh";
  return e === true ? "evy" : e === false ? "evn" : "";
}
function goodsHtml() {
  const lines = FORM.goods || [];
  const cl = CUR.customs?.lines || [];
  const rows = lines.map((g, i) => {
    const c = cl[i] || {};
    const cells = LINE_COLS.map(([k, , kind]) => {
      const p = `goods.${i}.${k}`;
      const ch = JSON.stringify(g[k] ?? null) !== JSON.stringify(getPath(CUR.record, p) ?? null) ? "changed" : "";
      return `<td class="${kind === "num" ? "n" : ""} ${flagFor(p)}"><input data-p="${p}" data-k="${kind}" value="${esc(g[k] ?? "")}" class="${ch} ${evClass(p)}" title="${esc(g[k] ?? "")}" style="${kind === "num" ? "text-align:right" : ""}"></td>`;
    }).join("");
    const duty = c.duty_rate == null ? "—" : `${(c.duty_rate * 100).toFixed(1)}%<br><span class="muted">${num(c.duty)}</span>`;
    let sub = "";
    if (c.origin && c.origin !== "invoice") {
      const kindc = String(c.origin).includes("Gemini") ? "ai" : "rule";
      sub = `<tr class="sub"><td colspan="8"><div class="cls"><span class="chip ${c.needs_review ? "warn" : kindc}" title="${esc(c.origin)}">${c.needs_review ? "confirm" : "classified by agent"}: ${esc(c.hs_code || "no match")} · ${Math.round((c.confidence || 0) * 100)}%</span>
        <span>${esc(c.reference || "")}</span>${(c.alternatives || []).length ? `<span class="muted">alternatives:</span>` : ""}` +
        (c.alternatives || []).slice(0, 3).map((a) => `<button class="chip" data-alt="${i}" data-code="${esc(a.hs_code)}" title="${esc(a.description)}">${esc(a.hs_code)}</button>`).join("") + `</div></td></tr>`;
    }
    return `<tr>${cells}<td class="n" title="${esc(c.rate_source || "")}">${duty}</td><td><button class="btn mini ghost" data-del="${i}" title="Remove line">✕</button></td></tr>${sub}`;
  }).join("");
  return `<table class="t goods"><colgroup><col style="width:27%"><col style="width:12%"><col style="width:11%"><col style="width:8%"><col style="width:11%"><col style="width:12%"><col style="width:12%"><col style="width:7%"></colgroup><thead><tr>${LINE_COLS.map(([, l, k]) => `<th class="${k === "num" ? "n" : ""}">${l}</th>`).join("")}<th class="n">Duty</th><th></th></tr></thead><tbody>${rows}</tbody></table>
  <button class="btn mini ghost" id="addLine" style="margin-top:6px">＋ Add line</button>`;
}

function findingsHtml() {
  const hs = (CUR.customs?.lines || []).filter((l) => l.origin && l.origin !== "invoice").map((l) => ({
    severity: l.needs_review ? "warning" : "info", agent: "Customs", field: `goods.${l.line}.hs_code`,
    message: l.hs_code ? `Line ${l.line + 1} “${l.description}” had no HS code. Suggested ${l.hs_code} (${l.reference || ""}), ${Math.round(l.confidence * 100)}% confidence` +
      (l.needs_review ? `: confirm it or pick an alternative (${(l.alternatives || []).map((a) => a.hs_code).join(", ") || "none"}).` : ".")
      : `Line ${l.line + 1} “${l.description}” has no HS code and nothing in the reference table matches: enter one.`,
  }));
  const all = [...(CUR.validation || []), ...(CUR.risk?.findings || []), ...hs];
  const order = { critical: 0, warning: 1, info: 2 };
  all.sort((a, b) => order[a.severity] - order[b.severity]);
  if (!all.length) return `<div class="banner ok">No findings. Every rule passed and every value was found in the source.</div>`;
  return `<div class="findings">${all.map((f) => `<div class="fd ${f.severity}" data-field="${esc(f.field || "")}"><div class="who">${esc(f.agent)} · ${esc(f.severity)}${f.field ? " · " + esc(f.field) : ""}</div>${esc(f.message)}</div>`).join("")}</div>`;
}

function decideHtml() {
  const s = CUR.status;
  if (s === "analysing" || s === "new") return `<div class="decide"><div class="banner info">The agents are working. The record fills in as each one finishes.</div></div>`;
  if (s === "failed") return `<div class="decide"><div class="banner bad">${esc(CUR.error)}</div><button class="btn" onclick="rerun()">Re-run agents</button></div>`;
  if (s === "anchored") {
    const a = CUR.anchor;
    let h = `<div class="banner ok"><b>Issued on-chain</b> · version ${a.version} · block ${a.block} · tx <span class="mono">${esc(short(a.tx, 8, 6))}</span><br>
      <a href="#" onclick="go('ebl');return false">Open the eBL →</a> &nbsp; <a href="#" onclick="go('docs');return false">Documents →</a></div>`;
    if (a.last_error) h += `<div class="banner bad">${esc(a.last_error)}</div>`;
    if (CUR.dirty || DIRTY) {
      h += DIRTY ? `<div class="banner warn">Save your changes first.</div>` :
        `<div class="banner warn">The record changed after the bill was issued. The carrier can re-issue corrected documents only while the exporter still holds the bill; the old fingerprints stay in the chain's history.</div>
         <textarea id="amendReason" placeholder="Reason for the amendment (written on-chain)"></textarea>
         <button class="btn go" id="amendBtn">Re-issue corrected documents (amend)</button>`;
    }
    return `<div class="decide">${h}</div>`;
  }
  const crit = CUR.criticals;
  let h = "";
  if (s === "blocked") h += `<div class="banner bad"><b>The smart contract refused to issue this bill:</b> ${esc(CUR.anchor?.error || "")}</div>`;
  if (DIRTY) h += `<div class="banner warn">You have unsaved changes. Save them so the agents re-check the record.</div>`;
  if (crit) h += `<div class="banner bad">${crit} critical finding(s) open. Fix the record, or write why you release anyway (kept in the audit trail).</div><textarea id="note" placeholder="Override reason"></textarea>`;
  else h += `<textarea id="note" placeholder="Optional note for the audit trail"></textarea>`;
  h += `<button class="btn go" id="approveBtn" ${DIRTY ? "disabled" : ""}>Approve &amp; issue eBL on-chain</button>
        <div class="faint" style="font-size:11.5px">Approving draws the Bill of Lading, quote and customs entry, fingerprints them and calls TradeLedger.issue() as the carrier.</div>`;
  return `<div class="decide">${h}</div>`;
}

function viewReview() {
  const ex = CUR.extraction || {};
  const doc = CUR.doc || {};
  const src = SRC_MODE === "pdf" ? `<iframe class="pdf" src="${CUR.source_url}#toolbar=0&view=FitH"></iframe>` : `<pre class="src">${esc(doc.text || "(not read yet)")}</pre>`;
  const q = CUR.quote, c = CUR.customs;
  const sum = `<div class="sumrow">${q ? (q.ok ? `<span>Freight <b>${num(q.total)} ${esc(q.currency)}</b> <span class="muted">(${esc(q.basis)}, ${q.transit_days} d)</span></span>` : `<span class="chip warn">${esc(q.error)}</span>`) : ""}
    ${c ? `<span>Duty <b>${num(c.total_duty)} ${esc(c.currency)}</b> <span class="muted">(${(c.effective_rate * 100).toFixed(1)}%)</span></span>` : ""}</div>`;
  const grp = ([g, fs]) => `<fieldset><legend>${g}</legend><div class="fgrid ${g === "Parties" ? "two" : ""}">${fs.map(fieldHtml).join("")}</div></fieldset>`;
  const recBody = FORM ? grp(GROUPS[0]) + `<fieldset><legend>Goods</legend>${goodsHtml()}</fieldset>` + GROUPS.slice(1).map(grp).join("")
    : `<div class="empty">Reading the document…</div>`;
  const risk = CUR.risk ? `<div class="risk ${CUR.risk.level}"><b>${CUR.risk.level}</b><span>risk · ${CUR.risk.findings.length} finding(s) · ${CUR.risk.chain?.checked ? (CUR.risk.chain.own ? "this shipment's bill is on-chain" : CUR.risk.chain.exists ? "bill already on-chain" : "no bill on-chain for this invoice") : "chain not checked"}</span></div>` : "";
  return `<div class="grid v-review">
    <section class="panel"><div class="ph">Source <span class="sub">${esc(CUR.source_name)}${doc.method ? " · " + esc(doc.method) : ""}</span>
      <span class="r"><span class="seg"><button data-src="pdf" class="${SRC_MODE === "pdf" ? "on" : ""}">PDF</button><button data-src="text" class="${SRC_MODE === "text" ? "on" : ""}">Text read</button></span></span></div>
      <div class="pb flush">${src}</div></section>
    <section class="panel"><div class="ph">Shipment record <span class="sub">${esc(ex.method || "")}</span>
      <span class="r"><span class="chip" title="Value found verbatim in the source"><span class="ev y"></span>in source</span><span class="chip"><span class="ev n"></span>not found</span><span class="chip"><span class="ev h"></span>edited</span>
      <button class="btn mini" id="discardBtn" ${DIRTY ? "" : "disabled"}>Discard</button><button class="btn mini primary" id="saveBtn" ${DIRTY ? "" : "disabled"}>Save &amp; re-check</button></span></div>
      <div class="pb">${sum}${recBody}</div></section>
    <section class="panel"><div class="ph">Checks &amp; decision</div><div class="pb">${risk}${findingsHtml()}</div>${decideHtml()}</section>
  </div>`;
}

function bindReview() {
  $$("[data-src]").forEach((b) => (b.onclick = () => { SRC_MODE = b.dataset.src; render(); }));
  $$("#main [data-p]").forEach((el) => el.addEventListener("input", () => {
    const k = el.dataset.k;
    let v = el.value;
    if (k === "num") { v = v.trim() === "" ? null : Number(String(v).replace(/,/g, "")); if (Number.isNaN(v)) v = null; }
    else v = v.trim() === "" ? null : v;
    setPath(FORM, el.dataset.p, v);
    el.classList.toggle("changed", JSON.stringify(v ?? null) !== JSON.stringify(getPath(CUR.record, el.dataset.p) ?? null));
    if (!DIRTY) { DIRTY = true; $("#saveBtn").disabled = false; $("#discardBtn").disabled = false; const a = $("#approveBtn"); if (a) a.disabled = true; renderStripDirty(); }
  }));
  $$("[data-alt]").forEach((b) => (b.onclick = () => { FORM.goods[+b.dataset.alt].hs_code = b.dataset.code; DIRTY = true; render(); }));
  $$("[data-del]").forEach((b) => (b.onclick = () => { FORM.goods.splice(+b.dataset.del, 1); DIRTY = true; render(); }));
  const add = $("#addLine"); if (add) add.onclick = () => { FORM.goods.push({ description: "New item", hs_code: null, country_of_origin: null, quantity: 1, unit_price: 0, total_value: 0 }); DIRTY = true; render(); };
  $("#saveBtn").onclick = save;
  $("#discardBtn").onclick = () => { FORM = clone(CUR.record); DIRTY = false; render(); };
  $$(".fd[data-field]").forEach((d) => (d.onclick = () => {
    const el = $(`#main [data-p="${CSS.escape(d.dataset.field)}"]`);
    if (el) { el.scrollIntoView({ block: "center", behavior: "smooth" }); el.focus(); }
  }));
  const ap = $("#approveBtn"); if (ap) ap.onclick = approve;
  const am = $("#amendBtn"); if (am) am.onclick = amend;
}
function renderStripDirty() { const s = $("#strip"); if (s && !$(".task.dirty", s)) s.insertAdjacentHTML("afterbegin", `<button class="task dirty"><b>●</b>Unsaved changes</button>`); }

async function save() {
  if (BUSY) return; BUSY = true;
  try { const v = await api(`/api/shipments/${CUR.id}/record`, { method: "PUT", json: { record: FORM, who: who() } }); DIRTY = false; setCur(v); toast("Saved. The rule agents re-checked the record.", "ok"); }
  catch (e) { toast(e.message, "bad"); }
  BUSY = false;
}
async function approve() {
  if (BUSY) return; BUSY = true;
  const b = $("#approveBtn"); b.disabled = true; b.textContent = "Drawing documents and signing as the carrier…";
  try {
    const v = await api(`/api/shipments/${CUR.id}/approve`, { method: "POST", json: { who: who(), note: $("#note")?.value || "" } });
    setCur(v);
    if (v.status === "anchored") toast(`Bill of Lading issued on-chain in block ${v.anchor.block}.`, "ok");
    else toast("The smart contract refused: " + (v.anchor?.error || ""), "bad");
  } catch (e) { toast(e.message, "bad"); render(); }
  BUSY = false;
}
async function amend() {
  if (BUSY) return; BUSY = true;
  try { const v = await api(`/api/shipments/${CUR.id}/amend`, { method: "POST", json: { who: who(), reason: $("#amendReason")?.value || "" } }); setCur(v); toast(`Amended: version ${v.anchor.version} anchored in block ${v.anchor.block}.`, "ok"); }
  catch (e) { toast(e.message, "bad"); try { setCur(await api(`/api/shipments/${CUR.id}`)); } catch { } }
  BUSY = false;
}

/* ------------------------------------------------------------------ agents */
const AGENT_NODE = { "Document reader": "extract", Extractor: "extract", Validator: "validate", Quoting: "quote", Customs: "customs", Risk: "risk", Drafter: "draft", Notary: "notarize" };
function nodeStatus(id) {
  const steps = (CUR.trace || []).filter((s) => AGENT_NODE[s.agent] === id || (id === "review" && s.kind === "human"));
  if (CUR.live && CUR.live.includes(id)) return "live";
  if (!steps.length) return "";
  if (steps.some((s) => s.status === "bad")) return "bad";
  if (steps.some((s) => s.status === "warn")) return "warn";
  return "ok";
}
function viewAgents() {
  const n = Object.fromEntries((META.nodes || []).map((x) => [x.id, x]));
  const box = (id) => { const st = nodeStatus(id); const x = n[id] || { agent: id, does: "" };
    return `<div class="node ${st} ${id === "review" ? "human" : ""}"><span class="st">${{ ok: "✓", warn: "!", bad: "✕", live: "…" }[st] || ""}</span><b>${esc(x.agent)}</b><div class="d">${esc(x.does)}</div></div>`; };
  const ar = `<span class="arrow">→</span>`;
  const flow = `<div class="flow">${box("extract")}${ar}${box("validate")}${ar}<div class="par">${box("quote")}${box("customs")}</div>${ar}${box("risk")}${ar}${box("review")}${ar}${box("draft")}${ar}${box("notarize")}</div>`;
  const steps = (CUR.trace || []).map((s) => `<div class="stp ${s.status === "bad" ? "bad" : ""}" style="--k:${KIND_VAR[s.kind] || "var(--line)"}">
      <span class="t">${tm(s.at)}</span><span class="a">${esc(s.agent)} <span class="chip ${s.kind}">${s.kind === "ai" ? "AI" : s.kind === "human" ? "you" : s.kind}</span></span>
      <span>${esc(s.summary)}</span><span class="t">${s.ms != null ? s.ms + " ms" : ""}</span>
      ${s.details && (Array.isArray(s.details) ? s.details.length : Object.keys(s.details).length) ? `<details><summary>details</summary><pre>${esc(JSON.stringify(s.details, null, 1))}</pre></details>` : ""}</div>`).join("");
  return `<div class="grid v-agents">
    <section class="panel"><div class="ph">Workflow <span class="sub">LangGraph: analysis graph → human gate → release graph. Quoting and customs run in parallel.</span></div>${flow}</section>
    <section class="panel"><div class="ph">Step log <span class="sub">${(CUR.trace || []).length} steps · colour = who acted (AI model, deterministic rule, blockchain, you)</span></div><div class="pb"><div class="steps">${steps || '<div class="muted">No steps yet.</div>'}</div></div></section>
  </div>`;
}

/* ------------------------------------------------------------------ documents */
function merkleSvg(anchor, selKind) {
  if (!anchor?.levels) return "";
  const levels = anchor.levels, W = 330, rowH = 62, H = rowH * levels.length + 34;
  const leaves = anchor.leaves || [];
  let sel = leaves.findIndex((l) => l.kind === selKind);
  const onPath = new Set(), sib = new Set();
  let i = sel;
  levels.forEach((lv, L) => { if (i < 0) return; onPath.add(`${L}:${i}`); if ((i ^ 1) < lv.length && L < levels.length - 1) sib.add(`${L}:${i ^ 1}`); i = Math.floor(i / 2); });
  const pos = (L, k) => { const n = levels[L].length; return { x: (W / n) * (k + 0.5), y: H - 34 - L * rowH - 14 }; };
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Merkle tree">`;
  levels.forEach((lv, L) => lv.forEach((h, k) => {
    if (L === levels.length - 1) return;
    const a = pos(L, k), b = pos(L + 1, Math.floor(k / 2));
    s += `<line x1="${a.x}" y1="${a.y - 11}" x2="${b.x}" y2="${b.y + 11}" stroke="${onPath.has(`${L}:${k}`) ? "var(--mark)" : "var(--line)"}" stroke-width="${onPath.has(`${L}:${k}`) ? 2 : 1.2}"/>`;
  }));
  levels.forEach((lv, L) => lv.forEach((h, k) => {
    const p = pos(L, k), top = L === levels.length - 1;
    const fill = onPath.has(`${L}:${k}`) ? "rgba(242,193,78,.22)" : sib.has(`${L}:${k}`) ? "rgba(141,180,226,.22)" : "var(--raised)";
    const stroke = top ? "var(--c-chain)" : onPath.has(`${L}:${k}`) ? "var(--mark)" : sib.has(`${L}:${k}`) ? "var(--c-ai)" : "var(--line)";
    s += `<rect x="${p.x - 40}" y="${p.y - 11}" width="80" height="22" rx="5" fill="${fill}" stroke="${stroke}" stroke-width="${top ? 2 : 1}"/>`;
    s += `<text x="${p.x}" y="${p.y + 4}" text-anchor="middle">${esc(short(h, 4, 4))}</text>`;
    if (L === 0) s += `<text class="lbl" x="${p.x}" y="${p.y + 26}" text-anchor="middle">${esc({ bill_of_lading: "B/L", freight_quote: "Quote", customs_entry: "Customs", data_record: "Data" }[leaves[k]?.kind] || "")}</text>`;
    if (top) s += `<text class="lbl" x="${p.x + 46}" y="${p.y + 4}">root (on-chain)</text>`;
  }));
  return s + `</svg>`;
}
function viewDocs() {
  const a = CUR.anchor;
  if (!a || !a.leaves) return `<div class="empty"><h2>No documents yet</h2><p>The Bill of Lading, freight quote and customs entry are drawn only after you approve the record in <b>Review</b>. Their fingerprints then go on-chain.</p></div>`;
  const docs = CUR.documents || {};
  if (!a.leaves.some((l) => l.kind === DOC_SEL)) DOC_SEL = a.leaves[0].kind;
  const list = a.leaves.map((l) => `<button class="docbtn ${l.kind === DOC_SEL ? "on" : ""}" data-doc="${l.kind}"><b>${esc(l.title)}</b>
     <span class="hash">${esc(l.sha256)}</span>${docs[l.kind] ? `<span class="muted" style="font-size:11.5px">${esc(docs[l.kind].name)} · <a href="${docs[l.kind].url}&download=1">download</a></span>` : `<span class="muted" style="font-size:11.5px">canonical JSON of the approved record</span>`}</button>`).join("");
  const d = docs[DOC_SEL];
  const viewer = d ? `<iframe class="pdf" src="${d.url}#toolbar=0&view=FitH"></iframe>` : `<pre class="src">${esc(JSON.stringify(CUR.record, null, 2))}</pre>`;
  const leaf = a.leaves.find((l) => l.kind === DOC_SEL) || {};
  const b = CUR.bill || {};
  const same = (x, y) => x && y && x.toLowerCase() === y.toLowerCase();
  const hist = (a.history || []).map((h) => `<div class="evc"><b>Version ${h.version}</b> · ${esc(h.action)} · block ${h.block}<div class="m">root ${esc(short(h.root, 10, 8))} · tx ${esc(short(h.tx, 8, 6))}</div></div>`).join("");
  return `<div class="grid v-docs">
    <section class="panel"><div class="ph">Bundle <span class="sub">version ${a.version}</span></div><div class="pb"><div class="doclist">${list}</div>
      <p class="muted" style="font-size:12px;margin-top:10px">Each fingerprint is the SHA-256 of the exact file. Change one byte and the fingerprint changes completely.</p></div></section>
    <section class="panel"><div class="ph">${esc(leaf.title || "")}</div><div class="pb flush">${viewer}</div></section>
    <section class="panel"><div class="ph">On-chain commitment</div><div class="pb">
      <div class="tree">${merkleSvg(a, DOC_SEL)}</div>
      <p class="muted" style="font-size:12px">Yellow: the path from the selected document to the root. Blue: the sibling hashes that form its Merkle proof (${(leaf.proof || []).length}). Only the root is stored on-chain; one 32-byte value commits all ${a.leaves.length} documents.</p>
      <dl class="kv">
        <dt>Shipment ID</dt><dd class="mono">${esc(short(a.shipment_id, 10, 8))}</dd>
        <dt>Bundle root</dt><dd class="mono">${esc(short(a.root, 10, 8))}</dd>
        <dt>Root on-chain</dt><dd class="mono">${esc(short(b.bundle_root, 10, 8))} ${same(a.root, b.bundle_root) ? '<span class="chip ok">match</span>' : '<span class="chip bad">differs</span>'}</dd>
        <dt>B/L hash on-chain</dt><dd class="mono">${esc(short(b.bol_hash, 10, 8))} ${same(a.bol_hash, b.bol_hash) ? '<span class="chip ok">match</span>' : '<span class="chip bad">differs</span>'}</dd>
        <dt>Transaction</dt><dd class="mono">${esc(short(a.tx, 10, 8))}</dd>
        <dt>Block · gas</dt><dd>${a.block} · ${num(a.gas, 0)}</dd>
        <dt>Contract</dt><dd class="mono">${esc(short(a.contract, 8, 6))}</dd>
      </dl>
      <h4 style="margin:12px 0 6px;font-size:12.5px">Versions</h4><div class="ev-list">${hist}</div>
    </div></section></div>`;
}
function bindDocs() { $$("[data-doc]").forEach((b) => (b.onclick = (e) => { if (e.target.tagName === "A") return; DOC_SEL = b.dataset.doc; render(); })); }

/* ------------------------------------------------------------------ eBL */
function lifecycle(hist, bill) {
  const has = (ev, f) => hist.some((h) => h.event === ev && (!f || f(h)));
  const to = (role) => (h) => h.args?.to?.role === role;
  const steps = [
    ["Issued", has("BillIssued")], ["Endorsed to bank", has("BillTransferred", to("bank"))], ["Endorsed to importer", has("BillTransferred", to("consignee"))],
    ["Customs cleared", has("CustomsCleared")], ["Surrendered", has("BillSurrendered")], ["Cargo released", has("GoodsDelivered")],
  ];
  const nowIdx = steps.findIndex((s) => !s[1]);
  return `<div class="lifecycle">${steps.map((s, i) => `${i ? `<div class="lc-line ${s[1] ? "done" : ""}"></div>` : ""}<div class="lc ${s[1] ? "done" : ""} ${i === nowIdx ? "now" : ""}"><span class="dot">${s[1] ? "✓" : i + 1}</span>${s[0]}</div>`).join("")}</div>`;
}
function argTxt(a) {
  return Object.entries(a || {}).filter(([k]) => !["id", "ref"].includes(k)).map(([k, v]) => {
    if (v && typeof v === "object" && v.address) return `${k}: ${v.role ? party(v.role).name : short(v.address)}`;
    if (typeof v === "string" && v.startsWith("0x") && v.length > 20) return `${k}: ${short(v, 6, 4)}`;
    return `${k}: ${v}`;
  }).join(" · ");
}
function viewEbl() {
  const b = CUR.bill;
  if (!b) {
    const why = CUR.status === "blocked" ? `<div class="banner bad" style="margin-top:10px"><b>Refused by the smart contract:</b> ${esc(CUR.anchor?.error || "")}</div>` : "";
    return `<div class="empty"><h2>No electronic Bill of Lading yet</h2><p>Approve the record in <b>Review</b>. The carrier's wallet then calls <span class="mono">TradeLedger.issue()</span> and the bill appears here, held by the exporter.</p>${why}</div>`;
  }
  const hist = CUR.history || [];
  const blocked = CUR.status === "blocked";
  const note = blocked ? `<div class="banner bad" style="grid-column:1/-1"><b>This shipment's bill was refused by the contract</b> (“${esc(CUR.anchor?.error || "")}”). What you see below is the bill that was already on-chain for ${esc(CUR.record?.invoice_number || "")} from the earlier shipment, which is why a second one could not be issued.</div>` : "";
  const parties = (META.parties || []).map((p) => `<div class="party ${p.role === b.holder_role ? "holder" : ""} ${p.role === ACTING ? "acting" : ""}" data-role="${p.role}">
      <span class="nm">${esc(p.name)}</span><span class="bl">${esc(p.blurb)}</span><span class="hash">${esc(short(p.address, 6, 4))}</span></div>`).join("");
  const others = (META.parties || []).filter((p) => p.role !== ACTING && p.role !== "admin");
  const def = { shipper: "bank", bank: "consignee" }[ACTING] || others[0]?.role;
  const sign = `Sign as ${esc(party(ACTING).name)}`;
  const dis = blocked ? "disabled" : "";
  const actions = `<div class="actions">
    <div class="act"><span class="h">Endorse the bill</span><span class="d">Transfer title. Only the current holder can, and only while the bill is active.</span>
      <div class="row"><select id="toRole">${others.map((p) => `<option value="${p.role}" ${p.role === def ? "selected" : ""}>to ${esc(p.name)}</option>`).join("")}</select><button class="btn mini primary" data-act="transfer" ${dis}>${sign}</button></div></div>
    <div class="act"><span class="h">Record customs clearance</span><span class="d">Only the customs wallet. The carrier cannot release goods before this.</span><div class="row"><button class="btn mini primary" data-act="clear_customs" ${dis}>${sign}</button></div></div>
    <div class="act"><span class="h">Surrender the bill</span><span class="d">Only the named consignee, holding the bill, can claim the cargo.</span><div class="row"><button class="btn mini primary" data-act="surrender" ${dis}>${sign}</button></div></div>
    <div class="act"><span class="h">Release the cargo</span><span class="d">Only the issuing carrier, after surrender and clearance, exactly once.</span><div class="row"><button class="btn mini primary" data-act="deliver" ${dis}>${sign}</button></div></div>
  </div>`;
  const evs = hist.map((h) => `<div class="evc"><b>${esc(EVENT_TXT[h.event] || h.event)}</b> <span class="muted">· block ${h.block} · ${tm(h.ts)}</span><div class="m">${esc(argTxt(h.args))}</div><div class="m">tx ${esc(short(h.tx, 10, 6))}</div></div>`).join("");
  const tries = (CUR.ledger_log || []).slice().reverse().map((e) => `<div class="evc ${e.ok ? "" : "rej"}"><b>${esc(party(e.as_role).name)}</b>: ${esc(e.label)}${e.to_role ? " → " + esc(party(e.to_role).name) : ""}
      <div class="m">${e.ok ? `accepted · block ${e.block} · ${num(e.gas, 0)} gas` : `refused by the contract: “${esc(e.error)}” (simulated first, so nothing was spent)`} · ${tm(e.at)}</div></div>`).join("");
  return `<div class="grid v-ebl">${note}${lifecycle(hist, b)}
    <section class="panel"><div class="ph">Parties &amp; title <span class="sub">click a party to act as them; every button signs with that party's own key</span></div><div class="pb">
      <div class="parties">${parties}</div>${actions}
      <dl class="kv" style="margin-top:12px"><dt>Status</dt><dd>${esc(b.status)}${b.customs_cleared ? ' <span class="chip ok">customs cleared</span>' : ""}</dd>
      <dt>Holder</dt><dd>${esc(party(b.holder_role).name)} <span class="hash">${esc(b.holder)}</span></dd>
      <dt>Version · transfers</dt><dd>${b.version} · ${b.transfers}</dd><dt>B/L fingerprint</dt><dd class="mono">${esc(b.bol_hash)}</dd><dt>Bundle root</dt><dd class="mono">${esc(b.bundle_root)}</dd></dl>
    </div></section>
    <section class="panel"><div class="ph">History <span class="sub">events read back from the chain, oldest first</span></div><div class="pb">
      <div class="ev-list">${evs || '<div class="muted">No events.</div>'}</div>
      <h4 style="margin:14px 0 6px;font-size:12.5px">Attempts from this screen</h4><div class="ev-list">${tries || '<div class="muted">None yet. Try something the rules forbid, e.g. the bank releasing the cargo.</div>'}</div>
    </div></section></div>`;
}
function bindEbl() {
  $$(".party[data-role]").forEach((p) => (p.onclick = () => { ACTING = p.dataset.role; render(); }));
  $$("[data-act]").forEach((btn) => (btn.onclick = async () => {
    if (BUSY) return; BUSY = true; btn.disabled = true;
    try {
      const r = await api(`/api/shipments/${CUR.id}/ledger`, { method: "POST", json: { action: btn.dataset.act, as_role: ACTING, to_role: btn.dataset.act === "transfer" ? $("#toRole").value : null } });
      setCur(r.shipment);
      r.entry.ok ? toast(`${r.entry.label}: mined in block ${r.entry.block}.`, "ok") : toast(`Refused by the contract: ${r.entry.error}`, "bad");
    } catch (e) { toast(e.message, "bad"); render(); }
    BUSY = false;
  }));
}

/* ------------------------------------------------------------------ verify */
function viewVerify() {
  const issued = CUR.anchor && CUR.anchor.ok;
  const tampers = Object.entries(META.tampers || {}).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  const log = (CUR.verifications || []).slice().reverse().map((v) => `<div class="evc ${v.verdict === "authentic" ? "" : "rej"}"><b>${esc(v.verdict)}</b> · ${esc(v.name)}<div class="m">${esc(short(v.sha256, 10, 8))} · ${tm(v.at)}</div></div>`).join("");
  let res = `<div class="empty" style="margin-top:40px"><h2>Check a document against the chain</h2><p>Drop any PDF on the left: an issued document, an old version, an edited copy. The verdict comes from the smart contract, not from this app's files.</p></div>`;
  if (VERIFY) {
    const r = VERIFY;
    const V = { authentic: "AUTHENTIC", tampered: "TAMPERED", superseded: "OUTDATED", unknown: "NOT ANCHORED" }[r.verdict];
    res = `<div class="verdict ${r.verdict}"><div class="v">${V}</div><div>${esc(r.headline)}</div></div>
      ${r.tamper ? `<div class="banner warn" style="margin-bottom:10px">Forged copy: <b>${esc(r.tamper.label)}</b>. It looks like the real bill. <a href="${r.tamper.file}" target="_blank">Open the forged PDF</a> · <a href="${r.tamper.file}?download=1">download it</a> and drop it here yourself.</div>` : ""}
      <h4 style="margin:6px 0">How the verdict was reached</h4><ol class="chk">${r.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
      ${r.diff && r.diff.length ? `<h4 style="margin:12px 0 6px">What differs from the genuine document</h4><table class="t diff"><thead><tr><th>Genuine (anchored)</th><th>Presented</th></tr></thead><tbody>${r.diff.map((d) => `<tr><td class="g">${esc(d.genuine)}</td><td class="p">${esc(d.presented)}</td></tr>`).join("")}</tbody></table>` : ""}
      ${r.bill ? `<h4 style="margin:12px 0 6px">The bill on-chain right now</h4><dl class="kv"><dt>Status</dt><dd>${esc(r.bill.status)}</dd><dt>Holder</dt><dd>${esc(party(r.bill.holder_role).name)}</dd><dt>Version</dt><dd>${r.bill.version}</dd><dt>B/L fingerprint</dt><dd class="mono">${esc(r.bill.bol_hash)}</dd></dl>` : ""}`;
  }
  return `<div class="grid v-verify">
    <section class="panel"><div class="ph">Present a document</div><div class="pb">
      <label class="bigdrop" id="vdrop"><input type="file" id="vfile" accept="application/pdf"><b>Drop a PDF here</b><br><span>or click to choose</span></label>
      <div style="display:flex;flex-direction:column;gap:8px;margin-top:12px">
        <button class="btn" id="vIssued" ${issued ? "" : "disabled"}>Verify this shipment's issued Bill of Lading</button>
        <div style="display:flex;gap:6px"><select id="tKind" class="btn" style="flex:1" ${issued ? "" : "disabled"}>${tampers}</select><button class="btn danger" id="vForge" ${issued ? "" : "disabled"}>Forge a copy &amp; verify</button></div>
        ${issued ? "" : '<span class="muted" style="font-size:12px">Issue the bill first (Review → Approve).</span>'}
      </div>
      <h4 style="margin:16px 0 6px;font-size:12.5px">Checks on this shipment</h4><div class="ev-list">${log || '<div class="muted">None yet.</div>'}</div>
    </div></section>
    <section class="panel"><div class="ph">Verdict</div><div class="pb">${res}</div></section></div>`;
}
function bindVerify() {
  const drop = $("#vdrop"), inp = $("#vfile");
  inp.onchange = () => inp.files[0] && verifyFile(inp.files[0]);
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); e.dataTransfer.files[0] && verifyFile(e.dataTransfer.files[0]); };
  const vi = $("#vIssued"); if (vi) vi.onclick = async () => { try { VERIFY = await api(`/api/shipments/${CUR.id}/verify-issued`, { method: "POST", json: {} }); await reloadCur(); } catch (e) { toast(e.message, "bad"); } };
  const vf = $("#vForge"); if (vf) vf.onclick = async () => { try { VERIFY = await api(`/api/shipments/${CUR.id}/tamper`, { method: "POST", json: { kind: $("#tKind").value } }); await reloadCur(); } catch (e) { toast(e.message, "bad"); } };
}
async function verifyFile(file) {
  const fd = new FormData(); fd.append("file", file);
  try { VERIFY = await api("/api/verify", { method: "POST", body: fd }); await reloadCur(); } catch (e) { toast(e.message, "bad"); }
}
async function reloadCur() { CUR = await api(`/api/shipments/${CUR.id}`); render(); }

/* ------------------------------------------------------------------ chain explorer */
async function loadChain() {
  try { CHAIN = await api("/api/chain?limit=40"); } catch (e) { CHAIN = { error: e.message }; }
  if (VIEW === "chain") render();
}
function viewChain() {
  if (!CHAIN) return `<div class="empty"><span class="spin" style="display:inline-block"></span> Reading the chain…</div>`;
  if (CHAIN.error) return `<div class="empty"><h2>Chain unavailable</h2>${esc(CHAIN.error)}</div>`;
  const i = CHAIN.info;
  const wallets = i.parties.map((p) => `<tr><td>${esc(p.name)}</td><td class="mono">${esc(short(p.address, 6, 4))}</td><td class="n">${num(p.balance, 4)}</td></tr>`).join("");
  const blocks = CHAIN.blocks.map((b, k) => `${k ? `<div class="link"><span>#${CHAIN.blocks[k - 1].number}.parentHash ${esc(short(CHAIN.blocks[k - 1].parent, 6, 4))} = hash of #${b.number}</span></div>` : ""}
    <div class="blk"><div class="bh"><span class="bn">#${b.number}</span><span class="hash">${esc(short(b.hash, 10, 6))}</span><span class="muted" style="font-size:12px">${dt(b.ts)} · ${num(b.gas_used, 0)} gas</span></div>
    ${b.txs.map((t) => `<div class="tx"><b>${esc(t.from_role === "node account" ? "Node account" : party(t.from_role).name)}</b> → <span class="fn">${esc(t.fn)}</span>${t.value_eth ? ` <span class="muted">${t.value_eth} ETH</span>` : ""} <span class="chip ${t.status === "success" ? "ok" : "bad"}">${esc(t.status)}</span> <span class="muted" style="font-size:11.5px">${num(t.gas, 0)} gas</span>
      ${Object.keys(t.args || {}).length ? `<div class="ar">${esc(argTxt(t.args))}</div>` : ""}${(t.events || []).map((e) => `<div class="ar">⤷ ${esc(e.event)} ${esc(argTxt(e.args))}</div>`).join("")}<div class="ar">tx ${esc(t.hash)}</div></div>`).join("") || '<div class="muted" style="font-size:12px;margin-top:4px">no transactions</div>'}</div>`).join("");
  return `<div class="grid v-chain">
    <section class="panel"><div class="ph">Network <span class="r"><button class="btn mini" id="chRefresh">Refresh</button></span></div><div class="pb">
      <dl class="kv"><dt>Node</dt><dd>${esc(i.mode)}</dd><dt>Chain id</dt><dd>${i.chain_id}</dd><dt>Latest block</dt><dd>#${i.head}</dd>
        <dt>Contract</dt><dd class="mono">${esc(i.contract)}</dd><dt>Compiled with</dt><dd>${esc(i.compiler)}</dd><dt>Bills issued</dt><dd>${i.bills}</dd><dt>State</dt><dd>${esc(i.note)}</dd></dl>
      <h4 style="margin:14px 0 6px;font-size:12.5px">Wallets (one key pair per party)</h4>
      <table class="t"><thead><tr><th>Party</th><th>Address</th><th class="n">ETH (gas)</th></tr></thead><tbody>${wallets}</tbody></table>
      <p class="muted" style="font-size:12px">Each transaction is signed with the acting party's private key; the contract reads <span class="mono">msg.sender</span> to decide what that party may do.</p>
      <h4 style="margin:14px 0 6px;font-size:12.5px">Demo reset</h4>
      <div style="display:flex;flex-direction:column;gap:6px;align-items:flex-start">
      ${META.demo_snapshot ? `<button class="btn" id="restoreBtn" title="Put back the five prepared shipments and their chain (demo/demo_snapshot.zip)">Restore the saved demo runs</button>` : ""}
      <button class="btn danger" id="resetBtn">Delete all shipments and start a new chain</button></div>
    </div></section>
    <section class="panel"><div class="ph">Blocks <span class="sub">newest first; each block stores the hash of the one before it</span></div><div class="pb"><div class="blocks">${blocks}</div></div></section></div>`;
}
function bindChain() {
  const r = $("#chRefresh"); if (r) r.onclick = loadChain;
  const rb = $("#restoreBtn");
  if (rb) rb.onclick = async () => {
    if (!rb.dataset.armed) { rb.dataset.armed = "1"; rb.textContent = "Click again: this replaces the current shipments"; setTimeout(() => { if (rb.isConnected) { delete rb.dataset.armed; rb.textContent = "Restore the saved demo runs"; } }, 4000); return; }
    try { await api("/api/reset", { method: "POST", json: { confirm: "RESET", mode: "demo" } }); CUR = null; FORM = null; DIRTY = false; META = await api("/api/meta"); renderModes(); await refreshList(); if (LIST.length) await open(LIST[LIST.length - 1].id); await loadChain(); toast("Saved demo runs restored.", "ok"); }
    catch (e) { toast(e.message, "bad"); }
  };
  const rs = $("#resetBtn");
  if (rs) rs.onclick = async () => {
    if (!rs.dataset.armed) { rs.dataset.armed = "1"; rs.textContent = "Click again to confirm"; setTimeout(() => { if (rs.isConnected) { delete rs.dataset.armed; rs.textContent = "Delete all shipments and start a new chain"; } }, 4000); return; }
    try { await api("/api/reset", { method: "POST", json: { confirm: "RESET" } }); CUR = null; FORM = null; DIRTY = false; META = await api("/api/meta"); renderModes(); await refreshList(); await loadChain(); toast("Demo reset: new chain, no shipments.", "ok"); }
    catch (e) { toast(e.message, "bad"); }
  };
}

/* ------------------------------------------------------------------ how it works */
function viewHow() {
  return `<div class="panel" style="width:100%"><div class="pb"><div class="how">
  <h2>CargoLedger: AI agents prepare the shipping documents, a blockchain controls the Bill of Lading</h2>
  <p>A Bill of Lading (B/L) is a <b>document of title</b>: whoever holds the original owns the cargo. Exporters pledge it to banks to get paid under letters of credit; importers present it to collect the goods. On paper it travels by courier for days, and forged or duplicate bills are a known route to fraud (the same cargo financed twice, goods released to the wrong party). Five organisations care about it, and none of them trusts the others' database.</p>
  <div class="cols">
    <div class="card"><h3>1 · AI agents prepare (off-chain)</h3><ul>
      <li><b>Extractor</b>: reads the invoice (OCR for scans). With Gemini, a rule-based parser reads it independently and disagreements are shown.</li>
      <li><b>Evidence check</b>: every extracted value is looked up in the source text; values that are not there are flagged.</li>
      <li><b>Validator</b>, <b>Quoting</b>, <b>Customs</b> (HS classification + duty), <b>Risk</b> (screening, dual-use goods, valuation, and a duplicate check on the chain).</li>
      <li><b>You</b> review, correct and approve. Nothing is issued before that.</li></ul></div>
    <div class="card"><h3>2 · Blockchain controls title (on-chain)</h3><ul>
      <li><b>Notary</b> fingerprints the approved documents (SHA-256), builds a Merkle tree and the carrier's wallet calls <span class="mono">issue()</span>.</li>
      <li>Title moves by <span class="mono">transfer()</span>, signed by the current holder's own key.</li>
      <li>Customs records clearance; the consignee surrenders; the carrier releases once.</li>
      <li>Anyone can verify a PDF: hash it, ask the contract.</li></ul></div>
  </div>
  <h3>What goes on-chain, and what does not</h3>
  <table class="t"><thead><tr><th>On-chain (public to the consortium, permanent)</th><th>Off-chain (each party's own storage)</th></tr></thead><tbody>
    <tr><td>Shipment ID = keccak256(invoice no.), invoice reference</td><td>The PDFs themselves</td></tr>
    <tr><td>SHA-256 of the B/L, Merkle root of the whole bundle</td><td>Prices, parties' addresses, goods details</td></tr>
    <tr><td>Carrier, shipper, consignee and current holder addresses; status; version</td><td>The AI's working: extraction, findings, step log</td></tr>
    <tr><td>Events: issued, amended, transferred, cleared, surrendered, delivered</td><td>Merkle proofs (re-derivable from the files)</td></tr></tbody></table>
  <h3>Rules the smart contract enforces (TradeLedger.sol)</h3>
  <div class="cols"><ul>
    <li>Only a registered carrier can issue, and only <b>one bill per invoice</b> (stops duplicate bills and double financing).</li>
    <li>Only the <b>current holder</b> can transfer the bill.</li>
    <li>The carrier can amend documents only while the exporter still holds the bill; once a bank has it, no silent swaps. Old fingerprints stay in the event history.</li></ul><ul>
    <li>Only the <b>customs</b> wallet can record clearance.</li>
    <li>Only the <b>named consignee</b>, holding the bill, can surrender it.</li>
    <li>The carrier releases the cargo <b>once</b>, only after surrender and customs clearance.</li></ul></div>
  <h3>Why a blockchain and not a shared database?</h3>
  <p>A database works when one party is trusted to run it. Here the carrier, banks, buyer and customs are separate organisations with conflicting incentives (a bank does not want the carrier able to rewrite a bill it has paid against). The chain gives them one shared record that no single member can edit, with the rules above executed identically by every node. If one company could be trusted to host it, a signed append-only log would be simpler, and that is the honest counter-argument.</p>
  <h3>Limits (say these before you are asked)</h3><ul>
    <li><b>Garbage in, garbage out</b>: the chain proves a document has not changed since it was anchored, not that it was true. That is why the AI checks and the human review happen <i>before</i> anchoring.</li>
    <li><b>One node</b>: the demo runs a real EVM in-process (or any node via <span class="mono">CHAIN_RPC_URL</span>). A real deployment would be a permissioned consortium chain (for example Hyperledger Besu) run by carriers, banks and customs.</li>
    <li><b>Keys</b>: demo wallets come from fixed seeds. Real parties would hold their own keys in hardware or custody wallets.</li>
    <li><b>Law</b>: an electronic B/L needs legal recognition; frameworks such as UNCITRAL's Model Law on Electronic Transferable Records (adopted, for example, by the UK's Electronic Trade Documents Act 2023) provide it.</li>
    <li><b>Privacy</b>: only hashes and an invoice reference are on-chain; even the reference could be replaced by its hash.</li></ul>
</div></div></div>`;
}

window.openNew = openNew; window.rerun = rerun; window.go = go;
boot();
