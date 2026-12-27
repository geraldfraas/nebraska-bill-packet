// Bill Watchlist: status, priority, hearings and new documents for up to 25 bills.
const KEY = "bill-watch-v1";
const WAIT = 60 * 60 * 1000; // bills do not move fast: one check an hour
const POSITIONS = ["", "Support", "Oppose", "Neutral", "Monitor"];
const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

let bills = [];
let times = {}; // hearing day -> {bill number: {committee, time, location}}
let working = false;

function el(tag, attrs = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node[k] = v;
  }
  node.append(...kids.filter((k) => k !== null && k !== undefined && k !== false && k !== ""));
  return node;
}
const say = (text, bad) => { $("status").textContent = text; $("status").className = bad ? "status error" : "status"; $("status").hidden = !text; };

/* ---------- saved list ---------- */
const text = (v, max = 400) => (typeof v === "string" ? v.slice(0, max) : "");
function tidy(b) {
  if (!b || !/^[1-9]\d*$/.test(b.id) || !BILL_RE.test(b.number)) return null;
  const list = (v) => (Array.isArray(v) ? v.slice(0, 200) : []);
  return {
    id: String(b.id), number: b.number, leg: /^[1-9]\d*$/.test(b.leg) ? String(b.leg) : null,
    title: text(b.title), introducer: text(b.introducer, 80),
    position: POSITIONS.includes(b.position) ? b.position : "", note: text(b.note, 1000),
    status: text(b.status, 60), priority: text(b.priority), hearing: /^\d{4}-\d\d-\d\d$/.test(b.hearing) ? b.hearing : "",
    history: list(b.history).map((h) => ({ date: text(h?.date, 10), what: text(h?.what) })),
    cs: !!b.cs, fiscal: list(b.fiscal).map((f) => text(f, 200)),
    news: list(b.news).map((n) => text(n)), checked: Number(b.checked) || 0,
  };
}
function load() {
  try {
    const saved = JSON.parse(storage(KEY) || "[]");
    bills = (Array.isArray(saved) ? saved : []).map(tidy).filter(Boolean).slice(0, MAX_BILLS);
  } catch (e) { bills = []; }
}
const save = () => storage(KEY, JSON.stringify(bills));

/* ---------- reading a bill page ---------- */
function isoDate(s) {
  const m = /\b([A-Za-z]{3,9})\.? (\d{1,2}), (\d{4})\b/.exec(s || "");
  const month = m ? MONTHS.indexOf(m[1].slice(0, 3).toLowerCase()) : -1;
  return month < 0 ? "" : m[3] + "-" + String(month + 1).padStart(2, "0") + "-" + m[2].padStart(2, "0");
}
const shortDate = (iso) => (iso ? iso.slice(5, 7) + "/" + iso.slice(8) + "/" + iso.slice(0, 4) : "");

function readHistory(doc) {
  for (const table of doc.querySelectorAll("table")) {
    const rows = [...table.querySelectorAll("tr")].map((tr) => [...tr.children].map((c) => clean(c.textContent)));
    const head = rows.find((r) => r.includes("Date") && r.includes("Description"));
    if (!head && !table.classList.contains("history")) continue;
    const d = head ? head.indexOf("Date") : 0, w = head ? head.indexOf("Description") : 1;
    const found = rows.map((r) => ({ date: isoDate(r[d]), what: r[w] || "" })).filter((h) => h.date && h.what);
    if (!found.length) continue;
    // Newest first, keeping the page's order within a day (turned around if the page runs oldest first).
    if (found[0].date < found[found.length - 1].date) found.reverse();
    return found.sort((a, b) => b.date.localeCompare(a.date));
  }
  throw new Problem("Could not read the bill's history.");
}

// Highest stage reached wins, so later housekeeping entries do not hide it.
const STAGES = [
  ["Passed Over Veto", /notwithstanding the (objections|veto)/i],
  ["Signed by Governor", /approved by (the )?governor/i],
  ["Vetoed", /without (the governor's |his |her )?approval|vetoed/i],
  ["Passed Final Reading", /passed on final reading/i],
  ["Indefinitely Postponed", /^(indefinitely postponed|.*bill indefinitely postponed)/i],
  ["Advanced to Final Reading", /for engrossment|placed on final reading/i],
  ["Select File", /select file|enrollment and review/i],
  ["General File", /general file/i],
  ["Hearing Set", /notice of (public )?hearing/i],
  ["In Committee", /referred to/i],
  ["Introduced", /introduc/i],
];
const stageOf = (history) => (STAGES.find(([, re]) => history.some((h) => re.test(h.what))) || ["See History"])[0];

// "Advanced to General File w/ AM701": the amendment number comes from the history.
function statusOf(history) {
  const stage = stageOf(history);
  if (stage !== "General File") return stage;
  const placed = history.find((h) => /placed on general file/i.test(h.what));
  const am = /\bwith (AM\d+)/i.exec(placed ? placed.what : "");
  return "Advanced to General File" + (am ? " w/ " + am[1] : "");
}

// Delaying motions still pending at the current stage. The history is newest first,
// so anything listed below the last advance belongs to an earlier stage and is dropped.
// Motions filed after it, even the same day, count. Cloture motions are not counted.
const ADVANCE = /^advanced to (enrollment and review|select file|final reading)/i;
function pendingMotions(history) {
  const advanced = history.findIndex((h) => ADVANCE.test(h.what));
  const filed = new Set(), closed = new Set();
  history.forEach(({ what }, i) => {
    const m = /\b(MO\d+)\b(.*)$/i.exec(what);
    if (!m) return;
    const id = m[1].toUpperCase(), rest = m[2].trim();
    if (/^(failed|prevailed|withdrawn|not considered|ruled out of order)\b/i.test(rest)) closed.add(id);
    else if (/^(indefinitely postpone|bracket|recommit|reconsider)\b.*\bfiled$/i.test(rest) && (advanced < 0 || i < advanced)) filed.add(id);
  });
  return [...filed].filter((id) => !closed.has(id)).sort((a, b) => a.slice(2) - b.slice(2));
}
const FINISHED = ["Passed Over Veto", "Signed by Governor", "Vetoed", "Passed Final Reading", "Indefinitely Postponed"];
const FILIBUSTER_AT = 3;

function readHearing(history) {
  const entry = history.find((h) => /hearing/i.test(h.what) && /notice|cancel/i.test(h.what));
  if (!entry || /cancel/i.test(entry.what)) return "";
  return isoDate(entry.what);
}

async function checkBill(b) {
  const page = await getText(billPath(b));
  const info = parseBill(page.html, page.path, b);
  const doc = parse(page.html);
  const history = readHistory(doc);
  const heading = [...doc.querySelectorAll("h1,h2,h3,h4")].map((h) => clean(h.textContent))
    .map((t) => new RegExp("^" + info.number + "\\s*[-\\u2013\\u2014:]\\s*(.+)$").exec(t)).find(Boolean);
  const by = [...doc.querySelectorAll("body *")].map((n) => /^Introduced By:\s*(.{1,80})$/i.exec(clean(n.textContent))).find(Boolean);

  let fiscal = b.fiscal, fiscalProblem = "";
  if (info.fiscal) {
    try {
      const got = await get(info.fiscal, MAX_PDF);
      if (got.path !== info.fiscal) {
        if (!noteStamp(got.path, info)) throw new Problem("unexpected redirect");
        fiscal = [got.path];
      } else fiscal = listNotes(new TextDecoder("utf-8").decode(got.bytes), info.fiscal, info);
    } catch (e) {
      if (e.noNote) fiscal = [];
      else fiscalProblem = "The fiscal note list could not be loaded.";
    }
  }

  const news = [];
  if (b.checked) {
    const seen = new Set(b.history.map((h) => h.date + h.what));
    history.filter((h) => !seen.has(h.date + h.what)).forEach((h) => news.push(shortDate(h.date) + ": " + h.what));
    if (info.found.cs && !b.cs) news.push("Committee Statement Posted");
    if (fiscal.some((f) => !b.fiscal.includes(f))) news.push(b.fiscal.length ? "Revised Fiscal Note Posted" : "Fiscal Note Posted");
  }
  const priority = history.find((h) => /priority bill/i.test(h.what));
  Object.assign(b, {
    leg: info.leg, history, status: statusOf(history), hearing: readHearing(history),
    priority: priority ? priority.what : "", cs: !!info.found.cs, fiscal,
    title: heading ? heading[1] : b.title, introducer: by ? by[1] : b.introducer,
    news: [...new Set([...b.news, ...news])].slice(-40),
    checked: fiscalProblem ? b.checked : Date.now(),
  });
  b.problem = fiscalProblem;
}

/* ---------- actions ---------- */
async function run(task) {
  if (working) return;
  working = true;
  document.querySelectorAll("button.act").forEach((x) => (x.disabled = true));
  try { await task(); }
  catch (e) {
    if (!(e instanceof Problem)) console.error(e);
    say(e instanceof Problem ? e.message : "Something went wrong. Reload and try again.", true);
  } finally {
    working = false;
    document.querySelectorAll("button.act").forEach((x) => (x.disabled = false));
    render();
  }
}

async function tryCheck(b) {
  try { await checkBill(b); }
  catch (e) {
    if (!(e instanceof Problem)) console.error(e);
    b.problem = e instanceof Problem ? e.message : "Could not check this bill.";
  }
  save();
}

async function addBills() {
  const inputs = $("add").value.split(/[,;\n]+/).map((s) => s.trim()).filter(Boolean);
  if (!inputs.length) throw new Problem("Enter a bill number or paste a bill page address.");
  const failed = [];
  for (const raw of inputs) {
    if (bills.length >= MAX_BILLS) { failed.push("The list is full at " + MAX_BILLS + " bills."); break; }
    say("Adding " + raw.slice(0, 40) + "...");
    try {
      const ref = await readBillInput(raw);
      if (bills.some((b) => b.id === ref.id)) continue;
      // A pasted address may not name the bill; the bill page does.
      let number = ref.number, leg = ref.leg;
      if (!number) {
        const page = await getText(billPath(ref));
        ({ number, leg } = parseBill(page.html, page.path, ref));
      }
      const b = tidy({ id: ref.id, number, leg });
      bills.push(b);
      await tryCheck(b);
    } catch (e) {
      failed.push(raw.slice(0, 40) + ": " + (e instanceof Problem ? e.message : "could not be added."));
    }
  }
  $("add").value = "";
  say(failed.join(" "), true);
  save();
}

async function checkAll() {
  const due = bills.filter((b) => Date.now() - b.checked >= WAIT);
  if (!due.length) return say("Every bill was checked within the last hour.");
  for (let i = 0; i < due.length; i++) {
    say("Checking " + due[i].number + " (" + (i + 1) + " of " + due.length + ")...");
    await tryCheck(due[i]);
    await new Promise((r) => setTimeout(r, 250));
  }
  const bad = due.filter((b) => b.problem).length;
  say("Checked " + (due.length - bad) + " of " + due.length + " bills.", bad > 0);
}

/* ---------- calendar ---------- */
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "America/Chicago" });
const icsText = (s) => s.replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\r?\n/g, "\\n");
// Calendar lines are limited in length; long ones continue on a line starting with a space.
const fold = (line) => (line.match(/.{1,60}/gu) || [""]).join("\r\n ");

function clock(s) {
  const m = /^(\d{1,2})(?::(\d\d))?\s*([ap])\.?\s*m/i.exec(s || "");
  if (!m) return null;
  return String((Number(m[1]) % 12) + (m[3].toLowerCase() === "p" ? 12 : 0)).padStart(2, "0") + (m[2] || "00") + "00";
}

async function calendar() {
  const past = $("past").checked;
  const set = bills.filter((b) => b.hearing && (past || b.hearing >= today()));
  if (!set.length) throw new Problem(past ? "No bill on the list has a hearing date." : "No upcoming hearings. Tick Include Past Hearings to test with older bills.");
  // One schedule page per hearing day supplies the time and room.
  const unread = [];
  for (const day of [...new Set(set.map((b) => b.hearing))]) {
    if (times[day] && day < today()) continue;
    say("Reading the schedule for " + shortDate(day) + "...");
    try {
      const page = await getText("/calendar/hearings.php?day=" + day);
      times[day] = {};
      for (const h of parseSchedule(page.html, page.path).hearings) {
        for (const item of h.items) times[day][item.label] = { committee: h.committee, time: h.time, location: h.location };
      }
    } catch (e) { unread.push(shortDate(day)); }
  }
  const info = (b) => times[b.hearing]?.[b.number] || {};
  const stamp = new Date().toISOString().replace(/[-:]|\.\d+/g, "");
  const out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Cameron's Toolkit//Bill Watchlist//EN",
    "BEGIN:VTIMEZONE", "TZID:America/Chicago",
    "BEGIN:DAYLIGHT", "DTSTART:19700308T020000", "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU", "TZOFFSETFROM:-0600", "TZOFFSETTO:-0500", "END:DAYLIGHT",
    "BEGIN:STANDARD", "DTSTART:19701101T020000", "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU", "TZOFFSETFROM:-0500", "TZOFFSETTO:-0600", "END:STANDARD",
    "END:VTIMEZONE"];
  let clashes = 0;
  for (const b of set) {
    const h = info(b), at = clock(h.time), date = b.hearing.replace(/-/g, "");
    const same = set.filter((o) => o !== b && o.hearing === b.hearing && clock(info(o).time) === at).map((o) => o.number);
    if (same.length) clashes++;
    out.push("BEGIN:VEVENT", "UID:" + b.id + "-" + date + "@cameronstoolkit.com", "DTSTAMP:" + stamp);
    if (at) out.push("DTSTART;TZID=America/Chicago:" + date + "T" + at, "DURATION:PT1H");
    else out.push("DTSTART;VALUE=DATE:" + date);
    out.push("SUMMARY:" + icsText(b.number + " hearing" + (h.committee ? " - " + h.committee : "") + (b.position ? " (" + b.position + ")" : "")));
    if (h.location) out.push("LOCATION:" + icsText(h.location));
    out.push("DESCRIPTION:" + icsText([b.title, b.note, same.length ? "Same time as " + same.join(", ") : "",
      at ? "Bills are heard in turn, so the actual time may be later." : "Time not found. Check the schedule.", SITE + billPath(b)].filter(Boolean).join("\n")));
    out.push("END:VEVENT");
  }
  out.push("END:VCALENDAR");
  download("bill-hearings.ics", "text/calendar", out.map(fold).join("\r\n") + "\r\n");
  say("Downloaded " + set.length + " hearings." + (clashes ? " " + clashes + " share a time with another." : "") +
    (unread.length ? " Times could not be read for " + unread.join(", ") + "." : ""), unread.length > 0);
}

function download(name, type, body) {
  const url = URL.createObjectURL(new Blob([body], { type }));
  const a = el("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60000);
}

async function restore(file) {
  let data;
  try { data = JSON.parse(await file.text()); } catch (e) { data = null; }
  const next = Array.isArray(data) ? data.map(tidy).filter(Boolean).slice(0, MAX_BILLS) : [];
  if (!next.length) throw new Problem("That file is not a watchlist backup.");
  if (bills.length && !(await ask("This replaces your current list, positions and notes with the backup.", "Yes, Replace List"))) return;
  bills = next;
  save();
}

/* ---------- pop-up ---------- */
// Every confirmation looks the same: "Are You Sure?", what will be lost, Cancel (preselected) and the action.
function ask(what, action) {
  return new Promise((done) => {
    $("clear-what").textContent = what;
    $("clear-yes").textContent = action;
    $("confirm").returnValue = "";
    $("confirm").addEventListener("close", () => done($("confirm").returnValue === "yes"), { once: true });
    $("confirm").showModal();
  });
}

/* ---------- screen ---------- */
// The newest referral wins, so a re-referred bill shows its current committee.
function committeeOf(history) {
  for (const { what } of history) {
    const m = /referred to (?:the )?(.+? Committee)\b/i.exec(what);
    if (m) return m[1].replace(/ Committee$/i, "");
  }
  return "";
}

function rows(b) {
  const link = (label, path) => el("a", { href: SITE + path, target: "_blank", rel: "noopener" }, label);
  const cell = (label, cls, ...kids) => el("td", { class: cls }, el("span", { class: "label" }, label), ...kids);
  const small = (...kids) => el("div", { class: "muted" }, ...kids);
  const sameDay = b.hearing >= today() ? bills.filter((o) => o !== b && o.hearing === b.hearing).map((o) => o.number) : [];
  const motions = FINISHED.includes(b.status) ? [] : pendingMotions(b.history);
  const warn = motions.length >= FILIBUSTER_AT;
  const select = el("select", { ariaLabel: "My position on " + b.number, onchange: (e) => { b.position = e.target.value; save(); } },
    ...POSITIONS.map((p) => el("option", { value: p, selected: p === b.position }, p || "Not Set")));
  const main = el("tr", {},
    cell("Bill", "c-bill", el("strong", {}, b.number), b.news.length > 0 && el("span", { class: "tag" }, "Updated"),
      b.title && el("div", {}, b.title), b.introducer && small(b.introducer),
      el("div", { class: "links" }, link("Bill Page", billPath(b)),
        b.cs && link("Committee Statement", "/FloorDocs/" + b.leg + "/PDF/CS/" + b.number + ".pdf"),
        b.fiscal[0] && link("Fiscal Note", b.fiscal[0]),
        el("button", { type: "button", class: "link", onclick: async () => {
          if (!working && await ask("This removes " + b.number + " and your position and notes on it.", "Yes, Remove Bill")) { bills = bills.filter((o) => o !== b); save(); render(); }
        } }, "Remove"))),
    cell("Status", "c-status", b.status && el("span", { class: "tag ready" }, b.status),
      warn && el("div", {}, el("span", { class: "tag warn" }, "Possible Filibuster")),
      warn && el("div", { class: "error" }, motions.length + " motions pending: " + motions.join(", ")),
      b.priority && el("div", {}, b.priority),
      b.history[0] && small("Latest: " + shortDate(b.history[0].date) + ", " + b.history[0].what)),
    cell("Committee", "c-committee", committeeOf(b.history) || small("None Listed")),
    cell("Hearing", "c-hearing", b.hearing ? shortDate(b.hearing) : small("None Listed"),
      b.hearing && small(b.hearing >= today() ? "Upcoming" : "Held"),
      sameDay.length > 0 && el("div", {}, el("span", { class: "tag" }, "Same Day as " + sameDay.join(", ")))),
    cell("My Position", "c-position", select),
    cell("My Notes", "c-notes", el("textarea", { value: b.note, rows: 3, maxLength: 1000, ariaLabel: "My notes on " + b.number,
      oninput: (e) => { b.note = e.target.value; save(); } }),
      small(b.checked ? "Checked " + new Date(b.checked).toLocaleString("en-US", { dateStyle: "short", timeStyle: "short" }) : "Not checked yet")));
  const extra = (b.news.length > 0 || b.problem) && el("tr", { class: "extra" }, el("td", { colSpan: 6 },
    b.news.length > 0 && el("div", { class: "news" }, el("strong", {}, "New Since You Last Looked"),
      el("ul", {}, ...b.news.map((n) => el("li", {}, n))),
      el("button", { type: "button", class: "link", onclick: () => { b.news = []; save(); render(); } }, "Mark as Seen")),
    b.problem && el("div", { class: "error" }, b.problem)));
  return el("tbody", { class: "bill" }, main, ...(extra ? [extra] : []));
}
/* ---------- sorting ---------- */
const SORT_KEY = "bill-watch-sort";
// Earliest to latest. Postponed bills and unknown stages have no place here and stay at the bottom.
const STAGE_ORDER = ["Introduced", "In Committee", "Hearing Set", "General File", "Select File",
  "Advanced to Final Reading", "Passed Final Reading", "Vetoed", "Passed Over Veto", "Signed by Governor"];
const billValue = (n) => (n.startsWith("LR") ? 1e7 : 0) + Number(n.replace(/\D/g, ""));
const SORTS = {
  added: null,
  committee: { key: (b) => committeeOf(b.history), words: ["Z to A", "A to Z"] },
  updates: { key: (b) => b.news.length, words: ["Most First", "Fewest First"] },
  number: { key: (b) => billValue(b.number), words: ["Highest First", "Lowest First"] },
  date: { key: (b) => b.history[0]?.date || "", words: ["Newest First", "Oldest First"] },
  status: { key: (b) => (b.history.length ? STAGE_ORDER.indexOf(stageOf(b.history)) : -1), words: ["Furthest First", "Earliest First"] },
};
let sortBy = "added", descending = false;

function sorted() {
  const sort = SORTS[sortBy];
  if (!sort) return bills;
  const missing = (v) => v === "" || v === -1;
  return [...bills].sort((a, b) => {
    const x = sort.key(a), y = sort.key(b);
    // Bills with nothing to sort by go last, whichever way the list runs.
    if (missing(x) || missing(y)) return missing(x) - missing(y) || billValue(a.number) - billValue(b.number);
    const d = typeof x === "string" ? x.localeCompare(y) : x - y;
    return (descending ? -d : d) || billValue(a.number) - billValue(b.number);
  });
}

function showSort() {
  $("sort").value = sortBy;
  $("direction").hidden = !SORTS[sortBy];
  if (SORTS[sortBy]) $("direction").textContent = (descending ? "\u2193 " : "\u2191 ") + SORTS[sortBy].words[descending ? 0 : 1];
}
function setSort(by, down) {
  sortBy = Object.hasOwn(SORTS, by) ? by : "added";
  descending = down;
  storage(SORT_KEY, sortBy + (descending ? " down" : " up"));
  showSort();
  render();
}

function render() {
  const table = $("table");
  table.querySelectorAll("tbody").forEach((x) => x.remove());
  table.append(...sorted().map(rows));
  $("sorting").hidden = bills.length < 2;
  $("list").hidden = !bills.length;
  $("clear").hidden = !bills.length;
  $("count").textContent = bills.length + " of " + MAX_BILLS + " Bills";
}

/* ---------- dark and light ---------- */
// Follows the device until the button is used; the choice is then remembered.
const THEME = "bill-watch-theme";
const darkNow = () => (document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark";
function setTheme(theme) {
  if (theme === "dark" || theme === "light") document.documentElement.dataset.theme = theme;
  $("theme").textContent = darkNow() ? "Day Mode" : "Night Mode";
}
setTheme(storage(THEME));
$("theme").addEventListener("click", () => { const next = darkNow() ? "light" : "dark"; storage(THEME, next); setTheme(next); });

load();
[sortBy, descending] = (([by, way]) => [Object.hasOwn(SORTS, by) ? by : "added", way === "down"])(storage(SORT_KEY).split(" "));
showSort();
render();
$("sort").addEventListener("change", (e) => setSort(e.target.value, false));
$("direction").addEventListener("click", () => setSort(sortBy, !descending));
$("add-form").addEventListener("submit", (e) => { e.preventDefault(); run(addBills); });
$("clear").addEventListener("click", async () => {
  if (working) return;
  const what = "This removes all " + bills.length + (bills.length === 1 ? " bill" : " bills") +
    ", with your positions and notes, from this browser. To keep a copy, choose Cancel and use Back Up List first.";
  if (!(await ask(what, "Yes, Clear Tracker"))) return;
  bills = []; save(); say(""); render();
});
$("check").addEventListener("click", () => run(checkAll));
$("cal").addEventListener("click", () => run(calendar));
$("backup").addEventListener("click", () => download("bill-watchlist-backup.json", "application/json", JSON.stringify(bills, null, 1)));
$("restore").addEventListener("change", (e) => { const f = e.target.files[0]; e.target.value = ""; if (f) run(() => restore(f)); });
