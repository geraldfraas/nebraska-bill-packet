// Cameron's Toolkit: Bill Packet relay (Cloudflare Worker).
// Lets the packet page read a short, fixed list of addresses on nebraskalegislature.gov.
// It stores nothing. Anything outside the list below is refused.

// Set to false once the page is live. While true, a copy of the page opened from a
// file on your computer can use the relay, so you can try it before publishing.
const ALLOW_LOCAL_PREVIEW = false;

const ALLOWED_ORIGINS = ["https://packet.cameronstoolkit.com", "https://tracker.cameronstoolkit.com"];
const SITE = "https://nebraskalegislature.gov";
const AGENT = "cameronstoolkit-bill-packet/1.0 (user-initiated retrieval)";
const MAX_PDF = 15 * 1024 * 1024;
const MAX_HTML = 2 * 1024 * 1024;

const BILL = "(?:LB[1-9]\\d{0,5}|LR[1-9]\\d{0,5}(?:CA)?)";
const PAGES = [
  /^\/calendar\/hearings\.php\?day=\d{4}-\d{2}-\d{2}$/,
  new RegExp("^/bills/view_bill\\.php\\?DocumentID=[1-9]\\d*(?:&docnum=" + BILL + ")?(?:&leg=[1-9]\\d*)?$"),
  /^\/bills\/view_fiscal\.php\?DocumentID=[1-9]\d*$/,
];
const PDFS = [
  new RegExp("^/FloorDocs/[1-9]\\d*/PDF/(?:Intro|SI|CS)/" + BILL + "\\.pdf$"),
  new RegExp("^/FloorDocs/[1-9]\\d*/PDF/FN/" + BILL + "_\\d{8}-\\d{6}\\.pdf$"),
];
const allowed = (path) => [...PAGES, ...PDFS].some((rule) => rule.test(path));

function originAllowed(origin) {
  return ALLOWED_ORIGINS.includes(origin) || (ALLOW_LOCAL_PREVIEW && origin === "null");
}

function reply(origin, body, status, extra = {}) {
  const headers = new Headers({ "cache-control": "no-store", vary: "Origin", ...extra });
  if (originAllowed(origin)) {
    headers.set("access-control-allow-origin", origin);
    headers.set("access-control-expose-headers", "x-final-path");
  }
  return new Response(body, { status, headers });
}

const json = (origin, data, status = 200) =>
  reply(origin, JSON.stringify(data), status, { "content-type": "application/json" });

// Bill-number search: the site answers with a redirect to the bill's page.
async function lookup(origin, number) {
  const m = /^(LB|LR)([1-9]\d{0,5})(CA)?$/.exec(number || "");
  if (!m || (m[1] === "LB" && m[3])) return json(origin, { error: "bad_number" }, 400);
  const upstream = await fetch(SITE + "/bills/search_by_number.php", {
    method: "POST",
    redirect: "manual",
    headers: { "User-Agent": AGENT, "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ Prefix: m[1], Number: m[2], Suffix: m[3] || "" }).toString(),
    signal: AbortSignal.timeout(20000),
  });
  return json(origin, { status: upstream.status, location: upstream.headers.get("location") });
}

async function relay(origin, path) {
  // Redirects are followed here, and only to addresses that are also on the list.
  for (let hop = 0; hop <= 3; hop++) {
    if (!allowed(path)) return json(origin, { error: "not_allowed" }, 403);
    const upstream = await fetch(SITE + path, {
      redirect: "manual",
      headers: { "User-Agent": AGENT },
      signal: AbortSignal.timeout(20000),
    });
    if ([301, 302, 303, 307, 308].includes(upstream.status)) {
      const next = new URL(upstream.headers.get("location") || "", SITE + path);
      if (next.origin !== SITE) return json(origin, { error: "bad_redirect" }, 502);
      path = next.pathname + next.search;
      continue;
    }
    if (upstream.status !== 200) {
      return reply(origin, "", upstream.status, { "x-final-path": path });
    }
    const pdf = PDFS.some((rule) => rule.test(path));
    const limit = pdf ? MAX_PDF : MAX_HTML;
    if (Number(upstream.headers.get("content-length") || 0) > limit) {
      return json(origin, { error: "too_large" }, 502);
    }
    // The body is passed straight through; the page checks its size again.
    return reply(origin, upstream.body, 200, {
      "content-type": pdf ? "application/pdf" : "text/html; charset=UTF-8",
      "x-content-type-options": "nosniff",
      // HTML is only ever read as text by the tool; never let it run from this address.
      "content-security-policy": "sandbox",
      "x-final-path": path,
    });
  }
  return json(origin, { error: "too_many_redirects" }, 502);
}

export default {
  async fetch(request) {
    const origin = request.headers.get("origin") || "";
    if (request.method !== "GET") return reply(origin, "Method not allowed", 405);
    if (!originAllowed(origin)) return reply(origin, "Not allowed", 403);
    const url = new URL(request.url);
    try {
      if (url.pathname === "/lookup") return await lookup(origin, url.searchParams.get("number"));
      return await relay(origin, url.pathname + url.search);
    } catch (error) {
      return json(origin, { error: "upstream_failed" }, 502);
    }
  },
};
