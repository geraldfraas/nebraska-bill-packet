// End-to-end check: the real page and relay code, with the Legislature's site simulated.
// Needs playwright and pdf-lib (NODE_PATH). Run: node tests/e2e.cjs
const fs = require("fs"), path = require("path"), assert = require("assert");
const { chromium } = require("playwright");
const { PDFDocument, PDFName } = require("pdf-lib");
const root = path.resolve(__dirname, "..");

(async () => {
  const tmp = fs.mkdtempSync("/tmp/packet-");
  fs.copyFileSync(path.join(root, "relay/worker.js"), tmp + "/w.mjs");
  fs.writeFileSync(tmp + "/w.mjs", fs.readFileSync(tmp + "/w.mjs", "utf8").replace("ALLOW_LOCAL_PREVIEW = false", "ALLOW_LOCAL_PREVIEW = true"));
  const worker = (await import(tmp + "/w.mjs")).default;
  const pdf = async (pages) => { const d = await PDFDocument.create(); for (let i = 0; i < pages; i++) d.addPage(); return d.save(); };
  const one = await pdf(1), two = await pdf(2);
  const row = (label, href, who, what) => `<tr><td><div class="row g-0"><div class="col-md-2"><span class="d-md-none"><b>Document: </b></span>${href ? `<a href="${href}">${label}</a>` : label}</div><div class="col-md-2">${who}</div><div class="col-md-8">${what}</div></div><form><input type="submit" value="Submit Comment Online"></form></td></tr>`;
  const schedule = `<html><body><h2>109th Legislature, 2nd Regular Session</h2><div class="card"><div class="card-header leg-header"><div class="row"><div class="col-6">Judiciary</div><div class="col-6"></div></div><small>Location: Room 1525<br />Time: 1:30 PM</small></div><table>
    ${row("LB966", "/bills/view_bill.php?DocumentID=63160", "Bosn", "Change provisions \u2014 test \u0141")}
    ${row("LB829", "/bills/view_bill.php?DocumentID=62944", "Lonowski", "Change audit provisions")}
    ${row("LB1", "/bills/view_bill.php?DocumentID=1", "Nobody", "A bill whose page fails")}
    ${row("Appointment", null, "Doe, Jane", "Board of Parole")}</table></div></body></html>`;
  const billPage = (n, id) => `<a href="../FloorDocs/109/PDF/Intro/${n}.pdf">Introduced</a><a href="../FloorDocs/109/PDF/SI/${n}.pdf">SOI</a><a href="/bills/view_fiscal.php?DocumentID=${id}">Fiscal Note</a><table class="history"><tr><td><a href="/FloorDocs/109/PDF/Intro/LB5.pdf">other</a></td></tr></table>`;
  const res = (body, type = "text/html", status = 200, headers = {}) => new Response(body, { status, headers: { "content-type": type, ...headers } });
  globalThis.fetch = async (url) => {
    const p = url.replace("https://nebraskalegislature.gov", "");
    if (p === "/bills/search_by_number.php") return res("", "text/html", 302, { location: "view_bill.php?DocumentID=63160" });
    if (p.startsWith("/calendar/")) return res(schedule);
    if (p.includes("view_bill.php?DocumentID=63160")) return res(billPage("LB966", 63160));
    if (p.includes("view_bill.php?DocumentID=62944")) return res(billPage("LB829", 62944));
    if (p === "/bills/view_fiscal.php?DocumentID=63160") return res('<a href="../FloorDocs/109/PDF/FN/LB966_20260213-132956.pdf">a</a><a href="../FloorDocs/109/PDF/FN/LB966_20260409-091211.pdf">b</a>');
    if (p === "/bills/view_fiscal.php?DocumentID=62944") return res("<p>none</p>");
    if (/LB966_2026|Intro\/LB|SI\/LB|LB829_2026/.test(p)) return res(p.includes("Intro") ? two : one, "application/pdf");
    return res("no", "text/html", 404);
  };
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 360, height: 800 }, acceptDownloads: true });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/*", async (route) => {
    const u = new URL(route.request().url());
    if (u.protocol === "file:") return route.continue();
    if (u.hostname !== "relay.cameronstoolkit.com") return route.abort();
    const r = await worker.fetch(new Request(u.href, { headers: { origin: "null" } }));
    route.fulfill({ status: r.status, headers: Object.fromEntries(r.headers), body: Buffer.from(await r.arrayBuffer()) });
  });
  const noScroll = async () => assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "horizontal scroll");
  await page.goto("file://" + root + "/index.html");
  if (await page.$("#relay")) await page.fill("#relay", "https://t.workers.dev");
  await page.fill("#day", "2026-01-29");
  await page.click("text=Show hearings");
  await page.click("text=Collect these bills");
  await page.waitForSelector("#results:visible");
  await noScroll();
  await page.screenshot({ path: tmp + "/phone.png", fullPage: true });
  console.log((await page.innerText("#results")));
  assert(await page.isDisabled("#download"), "needs acknowledgment");
  await page.check("#ack");
  const save = async (file) => {
    const [d] = await Promise.all([page.waitForEvent("download"), page.click("#download")]);
    await d.saveAs(tmp + "/" + file);
    console.log("downloaded", d.suggestedFilename(), tmp + "/" + file);
  };
  await save("hearing.pdf");
  await page.fill("#bill", "966");
  await page.click("text=Check documents");
  await page.waitForSelector("#results:visible");
  assert(await page.isDisabled("#download"));
  await page.check("#ack");
  await save("bill.pdf");
  await page.check("#duplex");
  await save("duplex.pdf");
  await page.click("text=Show Older Versions (1)");
  const old = page.getByLabel("Fiscal Note (Older, 02/13/2026 1:29 PM)");
  await old.waitFor();
  assert(!(await old.isChecked()), "older notes start unticked");
  await old.check();
  await noScroll();
  await page.screenshot({ path: tmp + "/older.png", fullPage: true });
  await page.uncheck("#duplex");
  await save("older.pdf");
  await page.click("#clear");
  assert((await page.innerText("dialog")).includes("Are You Sure?"));
  await page.click("dialog button:not(.danger)");
  assert(await page.isVisible("#results"), "Cancel keeps the results");
  await page.click("#clear");
  await Promise.all([page.waitForEvent("load"), page.click("dialog .danger")]);
  assert(await page.isHidden("#results"), "results cleared");
  assert.strictEqual(await page.inputValue("#bill"), "");
  assert.strictEqual(await page.inputValue("#day"), "");
  assert.deepStrictEqual(errors, []);
  await browser.close();
  // The relay refuses strangers and unlisted addresses.
  const status = async (p, origin) => (await worker.fetch(new Request("https://t.workers.dev" + p, { headers: { origin } }))).status;
  assert.strictEqual(await status("/calendar/hearings.php?day=2026-01-29", "https://evil.example"), 403);
  assert.strictEqual(await status("/bills/add_statement.php", "null"), 403);
  assert.strictEqual(await status("/FloorDocs/109/PDF/AM/AM1.pdf", "null"), 403);
  console.log("ALL OK", tmp);
})().catch((e) => { console.error(e); process.exit(1); });
