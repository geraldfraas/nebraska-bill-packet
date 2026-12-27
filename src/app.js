"use strict";
// Bill Packet: collects a committee hearing's (or one bill's) documents into one PDF.

// Filled in at go-live. While empty, the page asks for the relay address.
const RELAY = "https://relay.cameronstoolkit.com";

const SITE = "https://nebraskalegislature.gov";
const KINDS = ["introduced", "soi", "cs", "fiscal"];
const LABELS = {
  introduced: "Introduced Bill", soi: "Statement of Intent",
  cs: "Committee Statement", fiscal: "Fiscal Note (Newest)",
};
const FOLDERS = { introduced: "Intro", soi: "SI", cs: "CS" };
const BILL = "(?:LB[1-9]\\d*|LR[1-9]\\d*(?:CA)?)";
const BILL_RE = new RegExp("^" + BILL + "$");
const FIXED_RE = new RegExp("^/FloorDocs/([1-9]\\d*)/PDF/(Intro|SI|CS)/(" + BILL + ")\\.pdf$");
const MAX_PDF = 15 * 1024 * 1024;
const MAX_TOTAL = 192 * 1024 * 1024;
const MAX_PAGES = 500;
const MAX_BILLS = 25;

class Problem extends Error {
  constructor(message, missing = false) { super(message); this.missing = missing; }
}

/* ---------- relay ---------- */
const $ = (id) => document.getElementById(id);

function storage(key, value) {
  try {
    if (value === undefined) return localStorage.getItem(key) || "";
    localStorage.setItem(key, value);
  } catch (e) { /* private window: the address just is not remembered */ }
  return "";
}

function relayBase() {
  const raw = (RELAY || $("relay").value).trim().replace(/\/+$/, "");
  let url;
  try { url = new URL(raw); } catch (e) { throw new Problem("Enter the relay address first (under Setup)."); }
  const ours = /(^|\.)(workers\.dev|cameronstoolkit\.com)$/.test(url.hostname);
  if (url.protocol !== "https:" || !ours) {
    throw new Problem("The relay address must be an https workers.dev or cameronstoolkit.com address.");
  }
  return url.origin;
}

async function request(path) {
  const base = relayBase();
  try {
    return await fetch(base + path, { signal: AbortSignal.timeout(30000), credentials: "omit" });
  } catch (e) {
    throw new Problem(e.name === "TimeoutError"
      ? "The request timed out." : "Could not reach the relay.");
  }
}

async function get(path, limit) {
  const response = await request(path);
  const finalPath = response.headers.get("x-final-path") || path;
  if (response.status === 404 || response.status === 410) throw new Problem("Not posted on the Legislature's site.", true);
  if (!response.ok) throw new Problem("The request failed (HTTP " + response.status + ").");
  let bytes;
  try { bytes = new Uint8Array(await response.arrayBuffer()); }
  catch (e) { throw new Problem("The download was interrupted."); }
  if (bytes.length > limit) throw new Problem("The file is larger than the tool allows.");
  return { bytes, path: finalPath };
}

async function getText(path) {
  const got = await get(path, 2 * 1024 * 1024);
  return { html: new TextDecoder("utf-8").decode(got.bytes), path: got.path };
}

/* ---------- reading the Legislature's pages ---------- */
const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
const parse = (html) => new DOMParser().parseFromString(html, "text/html");

// A link on the Legislature's own site, resolved against its page; otherwise null.
function siteUrl(href, pagePath) {
  if (!href || /[\s\\]/.test(href)) return null;
  let url;
  try { url = new URL(href, SITE + pagePath); } catch (e) { return null; }
  if (url.origin !== SITE || url.username || url.password || url.hash) return null;
  if (url.pathname.includes("%") || url.pathname.includes("//")) return null;
  return url;
}

function billRef(url) {
  if (!url || url.pathname !== "/bills/view_bill.php") return null;
  const q = url.searchParams;
  const id = q.get("DocumentID");
  if (!/^[1-9]\d*$/.test(id || "")) return null;
  const number = q.get("docnum"), leg = q.get("leg");
  if (number !== null && !BILL_RE.test(number)) return null;
  if (leg !== null && !/^[1-9]\d*$/.test(leg)) return null;
  return { id, number, leg };
}

const billPath = (ref) => "/bills/view_bill.php?DocumentID=" + ref.id +
  (ref.number ? "&docnum=" + ref.number : "") + (ref.leg ? "&leg=" + ref.leg : "");

function parseSchedule(html, path) {
  const doc = parse(html);
  const legislature = /\b([1-9]\d*)(?:st|nd|rd|th) Legislature\b/.exec(doc.body.textContent);
  const hearings = [];
  for (const card of doc.querySelectorAll("div.card")) {
    const header = card.querySelector(".leg-header");
    if (!header) continue;
    const committee = clean(header.querySelector("div.row > div")?.textContent);
    if (!committee) throw new Problem("A hearing on that page has no committee name, so the page was not used.");
    const place = /Location:\s*(.*?)\s*Time:\s*(.*)$/.exec(clean(header.querySelector("small")?.textContent));
    const items = [];
    for (const row of card.querySelectorAll("table tr")) {
      const td = row.querySelector("td");
      if (td) items.push(parseItem(td, path));
    }
    hearings.push({ committee, location: place ? place[1] : "", time: place ? place[2] : "", items });
  }
  if (!hearings.length) throw new Problem("No hearings were found on that date.");
  return { legislature: legislature ? legislature[1] : null, hearings };
}

function parseItem(td, path) {
  td.querySelectorAll("span.d-md-none, form").forEach((el) => el.remove());
  const row = td.querySelector("div.row");
  const cols = row ? [...row.children].filter((el) => el.tagName === "DIV") : [];
  if (cols.length < 3) {
    return { label: "Unrecognized item", introducer: "", description: clean(td.textContent), note: "", id: null };
  }
  const label = clean(cols[0].textContent);
  const link = cols[0].querySelector("a[href]");
  let id = null;
  if (link && BILL_RE.test(clean(link.textContent))) {
    const ref = billRef(siteUrl(link.getAttribute("href"), path));
    if (ref && (ref.number === null || ref.number === label)) id = ref.id;
  }
  const introducer = clean(cols[1].textContent), description = clean(cols[2].textContent);
  row.remove();
  return { label, introducer, description, note: clean(td.textContent), id };
}

function parseBill(html, path, wanted) {
  const ref = billRef(siteUrl(path, "/"));
  if (!ref || ref.id !== wanted.id) throw new Problem("The bill page redirected to a different bill.");
  const doc = parse(html);
  // Bill history links to other bills, so it is not evidence of this page's identity.
  doc.querySelectorAll("table.history").forEach((el) => el.remove());
  const links = [...doc.querySelectorAll("a[href]")]
    .map((a) => siteUrl(a.getAttribute("href"), path)).filter(Boolean);
  const fixed = [];
  for (const url of links) {
    const m = !url.search && FIXED_RE.exec(url.pathname);
    if (m) fixed.push({ leg: m[1], kind: Object.keys(FOLDERS).find((k) => FOLDERS[k] === m[2]), number: m[3], path: url.pathname });
  }
  const intro = fixed.filter((f) => f.kind === "introduced");
  const ids = new Set((intro.length ? intro : fixed).map((f) => f.leg + " " + f.number));
  if (ids.size !== 1) throw new Problem("Could not tell which bill that page is for.");
  const [leg, number] = [...ids][0].split(" ");
  if ((wanted.leg && wanted.leg !== leg) || (wanted.number && wanted.number !== number)) {
    throw new Problem("The bill page did not match the bill requested.");
  }
  const found = {};
  for (const f of fixed) if (f.leg === leg && f.number === number) found[f.kind] = f.path;
  const listings = new Set();
  for (const url of links) {
    if (url.pathname !== "/bills/view_fiscal.php") continue;
    if (url.search !== "?DocumentID=" + ref.id) throw new Problem("The fiscal note link did not match the bill.");
    listings.add(url.pathname + url.search);
  }
  return { id: ref.id, leg, number, found, fiscal: [...listings][0] || null };
}

function noteStamp(path, bill) {
  const prefix = "/FloorDocs/" + bill.leg + "/PDF/FN/" + bill.number + "_";
  if (!path.startsWith(prefix)) return null;
  const m = /^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)\.pdf$/.exec(path.slice(prefix.length));
  if (!m) return null;
  const [y, mo, d, h, mi, s] = m.slice(1).map(Number);
  const date = new Date(Date.UTC(y, mo - 1, d, h, mi, s));
  const same = date.getUTCMonth() === mo - 1 && date.getUTCDate() === d && h < 24 && mi < 60 && s < 60;
  return same ? m.slice(1).join("") : null;
}

// Every listed note for this bill, newest first.
function listNotes(html, path, bill) {
  const notes = [];
  for (const a of parse(html).querySelectorAll("a[href]")) {
    const href = a.getAttribute("href");
    if (!(href.includes("/FN/") && href.includes(bill.number + "_"))) continue;
    const url = siteUrl(href, path);
    const stamp = url && !url.search && noteStamp(url.pathname, bill);
    // A bad link must not make an older note look like the newest one.
    if (!stamp) throw new Problem("A fiscal note link for this bill could not be read.");
    notes.push({ stamp, path: url.pathname });
  }
  if (!notes.length) throw Object.assign(new Problem("No fiscal note is posted yet.", true), { noNote: true });
  notes.sort((a, b) => b.stamp.localeCompare(a.stamp));
  return [...new Set(notes.map((n) => n.path))];
}

// "02/13/2026 1:29 PM", taken from the note's file name.
function noteDate(path, bill) {
  const s = noteStamp(path, bill);
  const hour = Number(s.slice(8, 10));
  return s.slice(4, 6) + "/" + s.slice(6, 8) + "/" + s.slice(0, 4) + " " +
    (hour % 12 || 12) + ":" + s.slice(10, 12) + (hour < 12 ? " AM" : " PM");
}

/* ---------- documents ---------- */
async function checkPdf(bytes) {
  if (new TextDecoder("latin1").decode(bytes.subarray(0, 5)) !== "%PDF-") throw new Problem("That file is not a PDF.");
  let doc;
  try { doc = await PDFLib.PDFDocument.load(bytes, { updateMetadata: false }); }
  catch (e) { throw new Problem("The PDF is unreadable or locked."); }
  const pages = doc.getPageCount();
  if (!pages || pages > MAX_PAGES) throw new Problem("The PDF has an unexpected number of pages.");
  return pages;
}

async function readyDoc(kind, path, bytes) {
  const pages = await checkPdf(bytes);
  return { kind, path, status: "ready", pages, bytes };
}

const failedDoc = (kind, path, error) => {
  if (!(error instanceof Problem)) console.error(error);
  return {
    kind, path, status: error.missing ? "missing" : "unverified",
    reason: error instanceof Problem ? error.message : "Unexpected error.",
  };
};

async function fetchDoc(kind, path) {
  try {
    const got = await get(path, MAX_PDF);
    if (got.path !== path) throw new Problem("The site redirected to a different file.");
    return await readyDoc(kind, path, got.bytes);
  } catch (e) { return failedDoc(kind, path, e); }
}

async function fiscalDoc(bill) {
  if (!bill.fiscal) {
    // Resolutions often have no fiscal note at all; an LB bill without the link is suspect.
    if (bill.number.startsWith("LR")) return null;
    return failedDoc("fiscal", null, new Problem("No fiscal note is posted yet.", true));
  }
  try {
    const got = await get(bill.fiscal, MAX_PDF);
    // With a single note, the listing address leads straight to the PDF.
    if (got.path !== bill.fiscal) {
      if (noteStamp(got.path, bill)) return await readyDoc("fiscal", got.path, got.bytes);
      throw new Problem("The fiscal note list redirected somewhere unexpected.");
    }
    const [newest, ...older] = listNotes(new TextDecoder("utf-8").decode(got.bytes), bill.fiscal, bill);
    const doc = await fetchDoc("fiscal", newest);
    if (older.length) {
      doc.older = older; // fetched only if asked for
      doc.label = "Fiscal Note (Newest, " + noteDate(newest, bill) + ")";
      doc.olderLabels = older.map((path) => "Fiscal Note (Older, " + noteDate(path, bill) + ")");
    }
    return doc;
  } catch (e) {
    const failed = failedDoc("fiscal", bill.fiscal, e);
    // A list that fails to load does not prove there is no note.
    if (!(e instanceof Problem && e.noNote)) failed.status = "unverified";
    return failed;
  }
}

async function collectBill(wanted) {
  const page = await getText(billPath(wanted));
  const bill = parseBill(page.html, page.path, wanted);
  const docs = [];
  // Two requests at a time, to go easy on the Legislature's site.
  const paths = ["introduced", "soi", "cs"].map((kind) => [kind,
    bill.found[kind] || "/FloorDocs/" + bill.leg + "/PDF/" + FOLDERS[kind] + "/" + bill.number + ".pdf"]);
  docs.push(...await Promise.all(paths.slice(0, 2).map(([k, p]) => fetchDoc(k, p))));
  const [cs, fiscal] = await Promise.all([fetchDoc(...paths[2]), fiscalDoc(bill)]);
  docs.push(cs);
  if (fiscal) docs.push(fiscal);
  return { ...bill, docs };
}

async function findByNumber(number) {
  const response = await request("/lookup?number=" + number);
  if (!response.ok) throw new Problem("The bill number lookup failed (HTTP " + response.status + ").");
  const answer = await response.json();
  const url = answer.location && siteUrl(answer.location, "/bills/search_by_number.php");
  const ref = billRef(url);
  if (![301, 302, 303, 307, 308].includes(answer.status) || !ref || (ref.number && ref.number !== number)) {
    throw new Problem("No bill page found for " + number + ". Check the number, or paste the bill page address.");
  }
  return { ...ref, number };
}

async function readBillInput(text) {
  const raw = text.trim();
  if (/^https?:/i.test(raw)) {
    const ref = billRef(siteUrl(raw, "/"));
    if (!ref) throw new Problem("That is not a valid bill page address.");
    return ref;
  }
  const value = raw.replace(/\s+/g, "").toUpperCase();
  let m;
  if ((m = /^(?:LB)?([1-9]\d{0,5})$/.exec(value))) return findByNumber("LB" + m[1]);
  if ((m = /^(?:LR)?([1-9]\d{0,5})CA$/.exec(value))) return findByNumber("LR" + m[1] + "CA");
  if ((m = /^LR([1-9]\d{0,5})$/.exec(value))) return findByNumber("LR" + m[1]);
  throw new Problem("Enter a bill number such as 451, LB451 or LR19CA, or paste a bill page address.");
}

/* ---------- building the PDF ---------- */
function addCover(pdf, fonts, title, subtitle, notice, items, footnote) {
  const { rgb } = PDFLib;
  const W = 612, H = 792, M = 54;
  const FLOOR = M + 40; // the space under this is kept for the notice
  const first = pdf.getPageCount();
  let page = pdf.addPage([W, H]), y = H - M;
  // The built-in fonts cover Western European text only.
  const safe = (font, text) => [...clean(text)].map((c) => {
    try { font.encodeText(c); return c; } catch (e) { return "?"; }
  }).join("");
  const put = (text, font, size, indent = 0, before = 0) => {
    const width = W - 2 * M - indent;
    const lines = [];
    let line = "";
    for (let word of safe(font, text).split(" ")) {
      while (font.widthOfTextAtSize(word, size) > width && word.length > 1) {
        let cut = word.length - 1;
        while (cut > 1 && font.widthOfTextAtSize(word.slice(0, cut), size) > width) cut--;
        if (line) { lines.push(line); line = ""; }
        lines.push(word.slice(0, cut));
        word = word.slice(cut);
      }
      const next = line ? line + " " + word : word;
      if (line && font.widthOfTextAtSize(next, size) > width) { lines.push(line); line = word; }
      else line = next;
    }
    if (line) lines.push(line);
    for (const l of lines) {
      const step = size * 1.3;
      if (y - before - step < FLOOR) { page = pdf.addPage([W, H]); y = H - M; before = 0; }
      y -= before + step;
      before = 0;
      page.drawText(l, { x: M + indent, y, size, font, color: rgb(0, 0, 0) });
    }
  };
  put(title, fonts.bold, 18);
  subtitle.forEach((s) => put(s, fonts.plain, 11, 0, 2));
  items.forEach((item, i) => {
    put(i + 1 + ". " + item.heading, fonts.bold, 11.5, 0, 12);
    if (item.detail) put(item.detail, fonts.plain, 10.5, 16, 2);
    item.notes.forEach((n) => put(n, fonts.plain, 9.5, 16, 2));
  });
  if (footnote) put(footnote, fonts.plain, 9, 0, 18);
  // The notice sits at the foot of every agenda page.
  for (const each of pdf.getPages().slice(first)) {
    each.drawText(safe(fonts.bold, notice), {
      x: M, y: M + 13, size: 10, font: fonts.bold, maxWidth: W - 2 * M, lineHeight: 13, color: rgb(0, 0, 0),
    });
  }
}

// Bookmarks: [{title, page, children: [...]}], pages counted from zero.
function addBookmarks(pdf, tree) {
  const { PDFName, PDFNumber, PDFHexString } = PDFLib;
  const context = pdf.context, pages = pdf.getPages();
  const build = (nodes, parentRef) => {
    const refs = nodes.map(() => context.nextRef());
    nodes.forEach((node, i) => {
      const dict = context.obj({ Parent: parentRef, Dest: [pages[node.page].ref, "Fit"] });
      dict.set(PDFName.of("Title"), PDFHexString.fromText(node.title));
      if (i > 0) dict.set(PDFName.of("Prev"), refs[i - 1]);
      if (i < nodes.length - 1) dict.set(PDFName.of("Next"), refs[i + 1]);
      if (node.children?.length) {
        const kids = build(node.children, refs[i]);
        dict.set(PDFName.of("First"), kids[0]);
        dict.set(PDFName.of("Last"), kids[kids.length - 1]);
        dict.set(PDFName.of("Count"), PDFNumber.of(-kids.length)); // starts closed
      }
      context.assign(refs[i], dict);
    });
    return refs;
  };
  const rootRef = context.nextRef();
  const top = build(tree, rootRef);
  context.assign(rootRef, context.obj({
    Type: "Outlines", First: top[0], Last: top[top.length - 1], Count: top.length,
  }));
  pdf.catalog.set(PDFName.of("Outlines"), rootRef);
}

const docLabel = (doc) => doc.label || LABELS[doc.kind];

async function appendDoc(pdf, doc, label) {
  try {
    const source = await PDFLib.PDFDocument.load(doc.bytes, { updateMetadata: false });
    const copied = await pdf.copyPages(source, source.getPageIndices());
    copied.forEach((p) => pdf.addPage(p));
  } catch (e) {
    throw new Problem("The " + docLabel(doc).toLowerCase() + " for " + label + " could not be combined.");
  }
}

// For two-sided printing: after an odd number of pages, add a blank back side.
function padToSheet(pdf) {
  const count = pdf.getPageCount();
  if (count % 2 === 0) return;
  const { width, height } = pdf.getPage(count - 1).getSize();
  pdf.addPage([width, height]);
}

const ordinal = (n) => {
  const x = Number(n);
  if (x % 100 >= 10 && x % 100 <= 20) return x + "th";
  return x + ({ 1: "st", 2: "nd", 3: "rd" }[x % 10] || "th");
};

/* ---------- screen ---------- */
function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node[k] = v;
  }
  node.append(...kids.filter((k) => k !== null && k !== undefined && k !== false));
  return node;
}

let schedule = null;   // parsed hearing day
let result = null;     // what has been collected
let busy = false;
let stopRequested = false;

function say(text, isError = false) {
  const box = $("status");
  box.textContent = text;
  box.className = isError ? "status error" : "status";
  box.hidden = !text;
}

async function run(task) {
  if (busy) return;
  busy = true;
  stopRequested = false;
  document.querySelectorAll("button.act").forEach((b) => (b.disabled = true));
  try { await task(); }
  catch (e) {
    if (!(e instanceof Problem)) console.error(e);
    say(e instanceof Problem ? e.message : "Something went wrong. Reload the page and try again.", true);
  } finally {
    busy = false;
    $("stop").hidden = true;
    document.querySelectorAll("button.act").forEach((b) => (b.disabled = false));
    if (result) refresh();
  }
}

function clearResult() {
  result = null;
  $("results").hidden = true;
  $("list").replaceChildren();
}

async function showHearings() {
  const day = $("day").value;
  clearResult();
  schedule = null;
  $("hearings").replaceChildren();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) throw new Problem("Choose a hearing date.");
  say("Reading the hearing schedule...");
  const page = await getText("/calendar/hearings.php?day=" + day);
  schedule = { day, ...parseSchedule(page.html, page.path) };
  for (const hearing of schedule.hearings) {
    const bills = new Set(hearing.items.filter((i) => i.id).map((i) => i.id)).size;
    const other = hearing.items.filter((i) => !i.id).length;
    $("hearings").append(el("li", {},
      el("div", {}, el("strong", {}, hearing.committee),
        el("span", { class: "muted" }, [hearing.location, hearing.time,
          bills + (bills === 1 ? " Bill" : " Bills"), other ? other + " Other" : ""].filter(Boolean).join(" \u00b7 "))),
      el("button", { type: "button", class: "act", onclick: () => run(() => collectHearing(hearing)) }, "Collect These Bills")));
  }
  say("");
}

async function collectHearing(hearing) {
  clearResult();
  const bills = hearing.items.filter((i) => i.id);
  const unique = new Set(bills.map((i) => i.id)).size;
  if (!unique) throw new Problem("That hearing lists no bills to collect.");
  if (unique > MAX_BILLS) throw new Problem("That hearing lists " + unique + " bills; the limit is " + MAX_BILLS + ".");
  const entries = [], seen = new Set();
  let total = 0;
  $("stop").hidden = false;
  for (const item of hearing.items) {
    if (!item.id) { entries.push({ item }); continue; }
    if (seen.has(item.id)) continue;
    seen.add(item.id);
    say("Collecting " + item.label + " (" + seen.size + " of " + unique + ")...");
    if (stopRequested) throw new Problem("Stopped. Nothing was kept.");
    try {
      const bill = await collectBill({ id: item.id, number: item.label, leg: schedule.legislature });
      total += bill.docs.reduce((n, d) => n + (d.bytes?.length || 0), 0);
      entries.push({ item, bill });
    } catch (e) {
      if (!(e instanceof Problem)) console.error(e);
      entries.push({ item, problem: "Could not read the bill: " + (e instanceof Problem ? e.message : "unexpected error") });
    }
    if (total > MAX_TOTAL) throw new Problem("These bills together are too large to combine in the browser.");
    await new Promise((r) => setTimeout(r, 250));
  }
  result = { type: "hearing", hearing, day: schedule.day, legislature: schedule.legislature, entries };
  render(hearing.committee + ", " + schedule.day);
}

async function collectOne() {
  clearResult();
  say("Finding the bill...");
  const wanted = await readBillInput($("bill").value);
  say("Collecting its documents...");
  const bill = await collectBill(wanted);
  const item = { label: bill.number, introducer: "", description: "", note: "", id: bill.id };
  result = { type: "bill", entries: [{ item, bill }] };
  render(bill.number + ", " + ordinal(bill.leg) + " Legislature");
}

function docRow(doc, ticked = true) {
  const box = el("input", { type: "checkbox", checked: ticked && doc.status === "ready", disabled: doc.status !== "ready", onchange: refresh });
  doc.box = box;
  const text = { ready: "Ready", missing: "Not Posted", unverified: "Could Not Load" }[doc.status];
  const detail = doc.status === "ready" ? doc.pages + (doc.pages === 1 ? " page" : " pages") : doc.reason;
  return el("li", { class: "doc" },
    el("label", {}, box, " " + docLabel(doc)),
    el("span", { class: "tag " + doc.status }, text),
    el("span", { class: "muted" }, detail),
    doc.path ? el("a", { href: SITE + doc.path, target: "_blank", rel: "noopener" }, "View Source") : null);
}

// Older fiscal notes are optional extras: leaving them out is not reported as an omission.
function olderRows(newest) {
  const list = el("ul", { class: "older" });
  const button = el("button", { type: "button", class: "act link", onclick: () => run(showOlder) },
    "Show Older Versions (" + newest.older.length + ")");
  async function showOlder() {
    const loaded = [];
    for (let i = 0; i < newest.older.length; i++) {
      say("Loading older fiscal notes (" + (i + 1) + " of " + newest.older.length + ")...");
      const doc = await fetchDoc("fiscal", newest.older[i]);
      doc.label = newest.olderLabels[i];
      loaded.push(doc);
    }
    const size = (docs) => docs.reduce((n, d) => n + (d.bytes?.length || 0), 0);
    const held = result.entries.reduce((n, e) => n + (e.bill ? size(withOlder(e.bill)) : 0), 0);
    if (held + size(loaded) > MAX_TOTAL) throw new Problem("Those older notes would make the packet too large.");
    newest.extra = loaded;
    list.replaceChildren(...loaded.map((d) => docRow(d, false)));
    button.remove();
    say("");
  }
  return el("li", { class: "doc-more" }, button, list);
}

// A bill's documents, with any loaded older notes right after the newest one.
const withOlder = (bill) => bill.docs.flatMap((d) => [d, ...(d.extra || [])]);

function render(title) {
  say("");
  $("title").textContent = title;
  const list = $("list");
  list.replaceChildren();
  for (const entry of result.entries) {
    const { item, bill } = entry;
    const card = el("div", { class: "bill" });
    const head = el("div", { class: "bill-head" });
    if (bill) {
      entry.box = el("input", { type: "checkbox", checked: bill.docs[0].status === "ready", disabled: bill.docs[0].status !== "ready", onchange: refresh });
      head.append(el("label", {}, entry.box, el("strong", {}, " " + item.label)));
    } else head.append(el("strong", {}, item.label));
    if (item.introducer) head.append(el("span", { class: "muted" }, item.introducer));
    card.append(head);
    if (item.description) card.append(el("p", {}, item.description));
    if (item.note) card.append(el("p", { class: "muted" }, item.note));
    if (bill) card.append(el("ul", { class: "docs" }, ...bill.docs.flatMap((d) => d.older ? [docRow(d), olderRows(d)] : [docRow(d)])));
    else card.append(el("p", { class: "muted" }, entry.problem || "No documents: this item is not a bill. It appears on the agenda page only."));
    if (bill && bill.docs[0].status !== "ready") card.append(el("p", { class: "error" }, "The introduced bill is not ready, so this bill cannot be included."));
    list.append(card);
  }
  $("ack").checked = false;
  $("results").hidden = false;
  refresh();
}

// What goes in the packet, and what is left out and worth saying so.
function plan() {
  const omissions = [];
  const entries = result.entries.map((entry) => {
    const { item, bill } = entry;
    if (!item.id) return { entry, docs: [], omitted: [] };
    let docs = [], omitted = [];
    if (!bill) omitted = [entry.problem];
    else if (!entry.box.checked) omitted = [bill.docs[0].status === "ready" ? "Left Out by Choice" : "Introduced Bill " + (bill.docs[0].status === "missing" ? "Not Posted" : "Could Not Load")];
    else {
      docs = withOlder(bill).filter((d) => d.box.checked && d.status === "ready");
      for (const d of bill.docs) {
        if (docs.includes(d)) continue;
        // A committee statement is written after the hearing, so none yet is normal.
        if (result.type === "hearing" && d.kind === "cs" && d.status === "missing") continue;
        const why = { ready: "Left Out by Choice", missing: "Not Posted", unverified: "Could Not Load" }[d.status];
        omitted.push(docLabel(d) + " (" + why + ")");
      }
    }
    const whole = !bill || !entry.box.checked;
    omitted.forEach((text) => omissions.push(item.label + (whole ? " (Whole Bill): " : ": ") + text));
    return { entry, docs, omitted };
  });
  const invalid = entries.some((p) => p.docs.length && p.docs[0].kind !== "introduced");
  return { entries, omissions, invalid };
}

function refresh() {
  if (!result) return;
  const p = plan();
  $("omissions").replaceChildren(...p.omissions.map((t) => el("li", {}, t)));
  $("partial").hidden = !p.omissions.length;
  const any = p.entries.some((e) => e.docs.length);
  $("download").disabled = busy || !any || p.invalid || (p.omissions.length > 0 && !$("ack").checked);
  $("why").textContent = p.invalid ? "The introduced bill must be ticked for every included bill."
    : !any ? "Nothing is selected." : "";
}

async function buildPacket() {
  const p = plan();
  say("Building the PDF...");
  const pdf = await PDFLib.PDFDocument.create();
  const bookmarks = [];
  const duplex = $("duplex").checked;
  let name, title;
  if (result.type === "hearing") {
    const { hearing, day, legislature } = result;
    const fonts = {
      plain: await pdf.embedFont(PDFLib.StandardFonts.Helvetica),
      bold: await pdf.embedFont(PDFLib.StandardFonts.HelveticaBold),
    };
    const date = new Date(day + "T12:00:00");
    const subtitle = ["Public Hearing - " + date.toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" })];
    const place = [hearing.location, hearing.time].filter(Boolean).join(" - ");
    if (place) subtitle.push(place);
    if (legislature) subtitle.push(ordinal(legislature) + " Legislature");
    const items = p.entries.map(({ entry, docs, omitted }) => {
      const { item } = entry, notes = [];
      if (!item.id) notes.push("No documents: this item is not a bill.");
      if (docs.length) notes.push("Included: " + docs.map(docLabel).join(", "));
      if (omitted.length) notes.push("Not Included: " + omitted.join("; "));
      if (item.note) notes.push(item.note);
      return { heading: item.introducer ? item.label + " - " + item.introducer : item.label, detail: item.description, notes };
    });
    // Some names already say what the body is, such as "Executive Board".
    const body = /\b(committee|board)\b/i.test(hearing.committee) ? hearing.committee : hearing.committee + " Committee";
    const notice = "This is not an official agenda of the business of the " + body + " or the Legislature.";
    addCover(pdf, fonts, hearing.committee, subtitle, notice, items,
      "Compiled from the Legislature's hearing schedule for " + day +
      ". The listed order may not be the order bills are heard. Committee statements are not expected before a hearing.");
    bookmarks.push({ title: "Agenda", page: 0 });
    if (duplex) padToSheet(pdf);
    const slug = hearing.committee.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60) || "Committee";
    name = slug + "_" + day + "_hearing-packet.pdf";
    title = hearing.committee + " hearing, " + day;
  }
  for (const { entry, docs } of p.entries) {
    if (!docs.length) continue;
    const { item, bill } = entry;
    const start = pdf.getPageCount(), children = [];
    for (const doc of docs) {
      children.push({ title: docLabel(doc), page: pdf.getPageCount() });
      await appendDoc(pdf, doc, item.label);
      if (duplex) padToSheet(pdf);
    }
    if (result.type === "hearing") {
      bookmarks.push({ title: item.introducer ? item.label + " - " + item.introducer : item.label, page: start, children });
    } else {
      bookmarks.push(...children);
      name = bill.number + "_" + ordinal(bill.leg) + "-Legislature_packet.pdf";
      title = bill.number + ", " + ordinal(bill.leg) + " Legislature";
    }
  }
  addBookmarks(pdf, bookmarks);
  pdf.setTitle(title);
  if (duplex) name = name.replace(/\.pdf$/, "_two-sided.pdf");
  const bytes = await pdf.save();
  const url = URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
  say("Downloaded " + name + " (" + pdf.getPageCount() + " pages).");
}

/* ---------- start ---------- */
if (RELAY) $("setup").remove();
else {
  $("relay").value = storage("packet-relay");
  $("setup").open = !$("relay").value;
  $("relay").addEventListener("change", () => storage("packet-relay", $("relay").value.trim()));
}
$("hearing-form").addEventListener("submit", (e) => { e.preventDefault(); run(showHearings); });
$("bill-form").addEventListener("submit", (e) => { e.preventDefault(); run(collectOne); });
$("day").addEventListener("change", () => { if (!busy) { $("hearings").replaceChildren(); clearResult(); } });
$("stop").addEventListener("click", () => { stopRequested = true; say("Stopping after this bill..."); });
$("ack").addEventListener("change", refresh);
$("download").addEventListener("click", () => run(buildPacket));
// Forced clear: reloading drops anything in progress and everything collected.
// It is never disabled, so it also gets a stuck page moving again.
$("clear").addEventListener("click", async () => {
  if ((busy || result) && !(await toolkitAsk("This clears the hearing, bills and documents collected on this page.", "Yes, Clear All"))) return;
  $("hearing-form").reset();
  $("bill-form").reset();
  location.reload();
});
