// Watchlist check with a simulated Legislature. Run: node tests/watch.cjs
const fs = require("fs"), path = require("path"), assert = require("assert");
const { chromium } = require("playwright");
const root = path.resolve(__dirname, "..");
(async () => {
  const tmp = fs.mkdtempSync("/tmp/watch-");
  let round = 1, calls = 0;
  const rows = (list) => `<table><thead><tr><th>Date</th><th>Description</th><th>Journal</th><th>Vote</th></tr></thead><tbody>${list.map(([d, w]) => `<tr><td>${d}</td><td>${w}</td><td>1</td><td></td></tr>`).join("")}</tbody></table>`;
  const bill = (n, id, list, cs) => `<h2>${n} - Test title for ${n}</h2><ul><li>Introduced By: <a href="#">Riepe</a></li></ul><a href="../FloorDocs/109/PDF/Intro/${n}.pdf">I</a>${cs ? `<a href="../FloorDocs/109/PDF/CS/${n}.pdf">CS</a>` : ""}<a href="/bills/view_fiscal.php?DocumentID=${id}">Fiscal Note</a>${rows(list)}`;
  const base = [["Jan 21, 2026", "Date of introduction"], ["Jan 23, 2026", "Referred to Health and Human Services Committee"], ["Feb 05, 2026", "Notice of hearing for February 11, 2026"]];
  const serve = (p) => {
    calls++;
    if (p.includes("DocumentID=63078") && p.includes("view_bill")) return [bill("LB1212", 63078, round === 1 ? base : [...base, ["Feb 18, 2026", "Riepe priority bill"], ["Mar 10, 2026", "Placed on General File with AM2477"]], round > 1)];
    if (p.includes("DocumentID=59015") && p.includes("view_bill")) return [bill("LB125", 59015, [["Jan 10, 2025", "Date of introduction"], ["Feb 05, 2025", "Notice of hearing for February 11, 2026"], ["Apr 17, 2026", "Indefinitely postponed"]], false)];
    if (p.startsWith("/bills/view_fiscal")) { const n = p.includes("63078") ? "LB1212" : "LB125"; const stamps = round === 1 ? ["20260201-090000"] : ["20260201-090000", "20260301-090000"]; return [stamps.map((s) => `<a href="/FloorDocs/109/PDF/FN/${n}_${s}.pdf">x</a>`).join("")]; }
    if (p.startsWith("/calendar/")) return [`<body>109th Legislature<div class="card"><div class="leg-header"><div class="row"><div>Health and Human Services</div></div><small>Location: Room 1510 Time: 1:30 PM</small></div><table>${["LB1212", "LB125"].map((n) => `<tr><td><div class="row"><div>${n}</div><div>x</div><div>y</div></div></td></tr>`).join("")}</table></div></body>`];
    return ["", 404];
  };
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 360, height: 800 }, acceptDownloads: true });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.route("**/*", (route) => {
    const u = new URL(route.request().url());
    if (u.protocol === "file:") return route.continue();
    if (u.hostname !== "relay.cameronstoolkit.com") return route.abort();
    const [body, status = 200] = serve(u.pathname + u.search);
    route.fulfill({ status, body, headers: { "access-control-allow-origin": "*", "access-control-expose-headers": "x-final-path", "x-final-path": u.pathname + u.search } });
  });
  await page.goto("file://" + root + "/watch.html");
  const url = (id, n) => `https://nebraskalegislature.gov/bills/view_bill.php?DocumentID=${id}&docnum=${n}&leg=109`;
  await page.fill("#add", url(63078, "LB1212") + ", " + url(59015, "LB125"));
  await page.click("#add-form button");
  await page.waitForFunction(() => document.querySelectorAll(".bill").length === 2 && !document.querySelector("#check").disabled, null, { timeout: 15000 }).catch(async (e) => { console.log(await page.innerText("main"), errors); throw e; });
  let shown = await page.innerText("#list");
  console.log(shown);
  assert(/Hearing Set/.test(shown) && /Indefinitely Postponed/.test(shown) && /Test title for LB1212/.test(shown) && /Riepe/.test(shown));
  const before = calls;
  await page.click("text=Check for Updates");
  await page.waitForSelector("text=within the last hour");
  assert.strictEqual(calls, before, "no requests inside the hour");
  await page.locator("textarea").first().fill("call sponsor");
  round = 2;
  await page.evaluate(() => { const l = JSON.parse(localStorage.getItem("bill-watch-v1")); l.forEach((b) => (b.checked -= 2 * 3600e3)); localStorage.setItem("bill-watch-v1", JSON.stringify(l)); });
  await page.waitForTimeout(800); // headless Chromium can lose storage written just before a reload
  await page.reload();
  await page.click("text=Check for Updates");
  await page.waitForSelector("text=Checked 2 of 2").catch(async (e) => { console.log("STATE", await page.innerText("body"), errors); throw e; });
  shown = await page.innerText("#list");
  for (const want of ["Advanced to General File w/ AM2477", "Riepe priority bill", "Committee Statement Posted", "Revised Fiscal Note Posted", "03/10/2026: Placed on General File"]) assert(shown.includes(want), want);
  assert.strictEqual(await page.locator("textarea").first().inputValue(), "call sponsor");
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "horizontal scroll");
  await page.screenshot({ path: tmp + "/w.png" });
  for (const want of ["Health and Human Services", "02/11/2026"]) assert(shown.includes(want), want);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.screenshot({ path: tmp + "/wide.png", fullPage: true });
  await page.setViewportSize({ width: 360, height: 800 });
  // Motion counting, using LB89's wording at three points in its life.
  const h = (...w) => w.map((what) => ({ what }));
  const early = ["Hunt MO4 Indefinitely postpone pursuant to Rule 6, Sec. 3(f) filed", "Hunt MO5 Bracket until June 9, 2025 filed", "Hunt MO6 Recommit to the Government, Military and Veterans Affairs Committee filed"];
  const later = [...early, "Hunt MO4 failed", "Hunt MO5 failed", "Hunt MO185 Reconsider the vote taken on MO4 filed", "Hunt MO185 failed", "Kauth MO193 Invoke cloture pursuant to Rule 7, Sec. 10 filed"];
  const count = (list) => page.evaluate((l) => pendingMotions(l), h(...list));
  assert.deepStrictEqual(await count(early), ["MO4", "MO5", "MO6"]);
  assert.deepStrictEqual(await count(later), ["MO6"]);
  assert.deepStrictEqual(await count([...early, "Hunt MO5 withdrawn", "Hunt MO6 pending"]), ["MO4", "MO6"]);
  // LB89 on April 22: newest first, with new motions filed the same day it advanced.
  const april22 = [
    "Hunt MO192 Recommit to the Government, Military and Veterans Affairs Committee filed",
    "Hunt MO191 Indefinitely postpone filed",
    "Hunt MO190 Recommit to the Government, Military and Veterans Affairs Committee filed",
    "Hunt MO189 Bracket until June 9, 2025 filed",
    "Advanced to Enrollment and Review Initial",
    ...[...early].reverse(),
  ];
  assert.deepStrictEqual(await count(april22), ["MO189", "MO190", "MO191", "MO192"]);
  // "Placed on Select File" a week later does not clear them; the next advance does.
  assert.strictEqual((await count(["Placed on Select File", ...april22])).length, 4);
  assert.deepStrictEqual(await count(["Advanced to Enrollment and Review for Engrossment", ...april22]), []);
  await page.evaluate((w) => { bills[0].history = w; bills[0].status = "Select File"; render(); }, h(...early).map((x) => ({ ...x, date: "2026-01-14" })));
  assert((await page.innerText("#list")).includes("Possible Filibuster"));
  await page.check("#past");
  const [d] = await Promise.all([page.waitForEvent("download"), page.click("#cal")]);
  await d.saveAs(tmp + "/c.ics");
  const ics = fs.readFileSync(tmp + "/c.ics", "utf8");
  console.log(ics);
  assert.strictEqual(ics.match(/BEGIN:VEVENT/g).length, 2);
  assert(ics.includes("DTSTART;TZID=America/Chicago:20260211T133000") && ics.replace(/\r\n /g, "").includes("Same time as LB125"));
  // The theme button flips the page and the choice survives a reload.
  const bg = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const light = await bg();
  await page.click("#theme");
  assert.notStrictEqual(await bg(), light);
  await page.reload();
  assert.strictEqual(await page.innerText("#theme"), "Day Mode");
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.screenshot({ path: tmp + "/dark.png" });
  await page.click("#theme");
  await page.screenshot({ path: tmp + "/light.png" });
  await page.click("#theme");
  await page.click("#theme");
  assert.strictEqual(await bg(), light);
  // Sorting, on made-up bills.
  const order = async (by, flip) => {
    await page.selectOption("#sort", by);
    if (flip) await page.click("#direction");
    return page.$$eval("tbody.bill strong:first-of-type", (n) => n.map((x) => x.textContent).filter((t) => /^L[BR]\d/.test(t)));
  };
  const kept = await page.evaluate(() => JSON.stringify(bills));
  await page.evaluate(() => {
    const make = (number, news, rows) => tidy({ id: number.slice(2), number, leg: "109", news, history: rows.map(([date, what]) => ({ date, what })) });
    bills = [
      make("LB89", ["a"], [["2025-06-06", "Approved by Governor"], ["2025-01-14", "Referred to Government Committee"]]),
      make("LB1212", ["a", "b"], [["2026-03-10", "Placed on General File"], ["2026-01-23", "Referred to Health Committee"]]),
      make("LB125", [], [["2025-04-17", "Indefinitely postponed"]]),
      make("LB7", [], [["2025-01-10", "Date of introduction"]]),
    ];
    render();
  });
  assert.deepStrictEqual(await order("number"), ["LB7", "LB89", "LB125", "LB1212"]);
  assert.deepStrictEqual(await order("number", true), ["LB1212", "LB125", "LB89", "LB7"]);
  assert.deepStrictEqual(await order("updates"), ["LB7", "LB125", "LB89", "LB1212"]);
  assert.deepStrictEqual(await order("date"), ["LB7", "LB125", "LB89", "LB1212"]);
  assert.deepStrictEqual(await order("status"), ["LB7", "LB1212", "LB89", "LB125"]);
  assert.deepStrictEqual(await order("status", true), ["LB89", "LB1212", "LB7", "LB125"]);
  assert.deepStrictEqual(await order("committee"), ["LB89", "LB1212", "LB7", "LB125"]);
  assert.deepStrictEqual(await order("committee", true), ["LB1212", "LB89", "LB7", "LB125"]);
  await page.screenshot({ path: tmp + "/sort.png" });
  await page.evaluate((s) => { bills = JSON.parse(s); setSort("added", true); }, kept);
  // Remove uses the same pop-up.
  await page.click("text=Remove >> nth=0");
  assert((await page.innerText("#confirm")).includes("Are You Sure?"));
  await page.click("#confirm button:not(.danger)");
  assert.strictEqual(await page.locator(".bill").count(), 2);
  // Clearing asks first; Cancel and Escape keep the list.
  for (const keep of [() => page.click("#confirm button:not(.danger)"), () => page.keyboard.press("Escape")]) {
    await page.click("#clear");
    assert((await page.innerText("#confirm")).includes("Are You Sure?"));
    await keep();
    assert.strictEqual(await page.locator(".bill").count(), 2);
  }
  await page.click("#clear");
  await page.click("text=Yes, Clear Tracker");
  await page.waitForFunction(() => !document.querySelector(".bill"));
  await page.reload();
  assert.strictEqual(await page.locator(".bill").count(), 0);
  assert.deepStrictEqual(errors, []);
  await browser.close();
  console.log("ALL OK", tmp);
})().catch((e) => { console.error(e); process.exit(1); });
