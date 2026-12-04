// The live view relay: the Kite recorder pushes a small snapshot of the latest prices every 5 seconds, the app reads it every 5 seconds.
//
//   POST /live/ingest    the recorder (GitHub Actions) sends {"quotes": {"NIFTY": {"ltp": ..., "bid": ..., ...}}}; needs LIVE_INGEST_TOKEN
//   GET  /live/snapshot  the app reads the latest quote of every symbol, each with its age in seconds; needs LIVE_READ_TOKEN
//   GET  /live/candles   one instrument's page: today's one-minute candles (candles.js) and its order book, five levels a side; needs LIVE_READ_TOKEN
//
// A push may name the feed it comes from ({"src": "u", "quotes": ...}; routes.js lists the codes; none means Kite). Which feed is SHOWN for which kind of instrument is the route
// table (routes.js, the Worker variable FEED_ROUTES): the first feed of the route that is fresh, so a dead feed is stepped over by itself.
//
// DISPLAY ONLY. Nothing here is read by the paper desk or any trading code, and nothing that arrives here can place an order. The prices are
// Zerodha's licensed market data, so the read endpoint is private: it answers only to the owner's key, never to the public site's visitors, and the
// data is never written to the repository or to Pages. Both secrets are Worker secrets (Cloudflare dashboard -> the Worker -> Settings -> Variables
// and Secrets). If either is missing or too short, or they are equal, the endpoints answer 503 and nothing is stored: it fails closed.
//
// The latest snapshot is kept in one Durable Object (class LiveBoard, binding LIVE) because a Worker has no memory shared between requests. It is held in memory only.
// Ages are worked out here, from this Worker's clock when each quote arrived, so a stale feed shows as stale whatever the phone's clock says.

import { KotakPoller, istParts, runCycle, inSession, SPECIAL_SESSIONS, nextGap, MIN_GAP_MS } from "./kotak.js";
import { Series, shardKeys, FLUSH_MS } from "./series.js";
import { PaperBook, cleanOrder, cleanResult, cleanState, MAX_LAB, MAX_SHADOW } from "./paper.js";
import { NewsBook } from "./news.js";
import { McxHistBook } from "./mcxhist.js";
import { PosBook } from "./posbook.js";
import { AlertBook } from "./alertbook.js";
import { Candles, candleKeys, cleanDepth } from "./candles.js";
import { SOURCES, PUSH_SOURCES, parseRoutes, pick, rank, freshest } from "./routes.js";

const MAX_BODY = 524288;                // bytes of one push (a batch of ~800 quotes is about 100 KB)
const MAX_SYMBOLS = 3000;               // in one push
const MAX_TOTAL = 6000;                 // symbols the board will ever hold: a stolen ingest key cannot grow it without bound
const EVICT_AGE_MS = 6 * 3600e3;        // audit K-18 (E-02): a full board refused new strikes while 1,745 names unchanged all day kept their places. When full, names no feed
const EVICT_BATCH = 300;                // has refreshed for 6 hours (no live price, so no live mark) make room, the oldest first, this many at a time
const SYMBOL = /^[A-Za-z0-9&_.:-]{1,40}$/;
const SEGMENTS = new Set(["idx", "eq", "fut", "bfo", "mcx", "cds", "opt", "mopt", "copt"]);      // mopt, copt: MCX and currency options, routed like their own segment (Fyers, Angel One first)
const isOpt = (s) => s === "opt" || s === "mopt" || s === "copt";
const NUMBERS = ["ltp", "bid", "ask", "bid_qty", "ask_qty", "vol", "oi", "chg"];
const WINDOW = ["hi", "lo"];            // the highest and lowest tick since the feed's previous push: they shape the minute's candle and are never stored on the quote or shown in the snapshot
const MAX_DEPTH = 2000;                 // instruments whose order book is held (the ones a feed sends five levels for)
const DEPTH_KEEP_MS = 86400e3;          // a book not refreshed for a day is dropped; the reply always carries its age, so an old one is never mistaken for a live one
const MIN_SECRET = 24;                  // characters

const JSON_HEADERS = { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff", "x-robots-tag": "noindex" };
const reply = (status, body) => new Response(JSON.stringify(body), { status, headers: JSON_HEADERS });

// Compare two secrets without leaking, through timing, how much of one matched: hash both to the same length first.
export async function same(a, b) {
	const enc = new TextEncoder();
	const [x, y] = await Promise.all([crypto.subtle.digest("SHA-256", enc.encode(String(a))), crypto.subtle.digest("SHA-256", enc.encode(String(b)))]);
	const u = new Uint8Array(x), v = new Uint8Array(y);
	let diff = 0;
	for (let i = 0; i < u.length; i++) diff |= u[i] ^ v[i];
	return diff === 0;
}

function bearer(request) {
	const m = /^Bearer\s+(\S+)$/.exec(request.headers.get("authorization") || "");
	return m ? m[1] : "";
}

// The two secrets must both be set, long enough and different, or the view is off.
// Two live sources feed one board: Kite's websocket (pushed by the recorder, source "z") and Kotak's REST quotes (polled by the board itself on a Durable Object alarm,
// source "k"). Per instrument the board keeps the latest quote of each, shows the fresher one with its source, and flags the instrument when the two disagree.
const FRESH_S = 60;                     // a quote this young counts as live for comparing and enriching
const TOL = { opt: 3.0, other: 0.5 };
// The second source a Kite price is checked against: Angel One when its price is fresh, else Kotak (owner, 30 Nov 2026). Both sides fresh (FRESH_S) and priced, or none.
const BACKUPS = ["a", "k"];
function backupOf(e, now) {
	if (!(e.z && e.z.ltp > 0 && (now - e.z.at) / 1000 <= FRESH_S)) return null;
	for (const c of BACKUPS) if (e[c] && e[c].ltp > 0 && (now - e[c].at) / 1000 <= FRESH_S) return e[c];
	return null;
}   // percent: options have wide spreads and thin books; a spot or a future that differs more than this between two brokers is a fault
const SEG_KOTAK = new Set(["nse_cm", "bse_cm", "nse_fo", "bse_fo"]);

export function configured(env) {
	const i = String(env.LIVE_INGEST_TOKEN || "").trim(), r = String(env.LIVE_READ_TOKEN || "").trim();
	return !!env.LIVE && i.length >= MIN_SECRET && r.length >= MIN_SECRET && i !== r;
}

// Why the view is off, for the 503 body: what is missing, never a value. The owner sets these in a dashboard and cannot run a command on the Worker, so "not switched on"
// alone leaves a typo in a name, a Text variable that a deploy wiped, a too-short string or the same string twice to be guessed at. Only a state per piece is given (missing,
// too short, ok, the same), plus the NAMES of the Worker's own LIVE* and KOTAK* settings so a misspelt name shows. No token, no length, no value, nothing that helps guess one.
export function whyOff(env) {
	const i = String(env.LIVE_INGEST_TOKEN || "").trim(), r = String(env.LIVE_READ_TOKEN || "").trim();
	const state = (v) => (!v ? "missing" : v.length < MIN_SECRET ? `too short (at least ${MIN_SECRET} characters)` : "ok");
	return {
		LIVE_object: env.LIVE ? "ok" : "missing (the Durable Object binding)",
		LIVE_INGEST_TOKEN: state(i),
		LIVE_READ_TOKEN: state(r),
		different: i && r && i === r ? "no: the two are the same string" : "ok",
		seen: Object.keys(env || {}).filter((k) => /^(LIVE|KOTAK)/i.test(k)).map((k) => (/^[A-Za-z][A-Za-z0-9_]{0,39}$/.test(k) ? k : "(an unusual setting name)")).sort().slice(0, 20),          // a name only if it looks like one: a `NAME=value` typed into the name box is never echoed
	};
}

// Read a request body at most `max` bytes, stopping at the cap: a chunked body with no Content-Length is never buffered whole. null = too large.
export async function readCapped(request, max) {
	if (!request.body) return "";
	const reader = request.body.getReader();
	const chunks = [];
	let n = 0;
	for (;;) {
		const { done, value } = await reader.read();
		if (done) break;
		n += value.byteLength;
		if (n > max) { try { await reader.cancel(); } catch (e) { /* already closed */ } return null; }
		chunks.push(value);
	}
	const all = new Uint8Array(n);
	let at = 0;
	for (const c of chunks) { all.set(c, at); at += c.byteLength; }
	return new TextDecoder().decode(all);
}

// Keep only what the app shows, as numbers: anything else in a push is dropped, never stored. One bad quote or name is skipped and counted, it does not
// poison the rest of the push; a push with no usable quote at all is refused. Returns {quotes, dropped} or null.
export function clean(body) {
	if (!body || typeof body !== "object" || !body.quotes || typeof body.quotes !== "object" || Array.isArray(body.quotes)) return null;
	const names = Object.keys(body.quotes);
	if (!names.length || names.length > MAX_SYMBOLS) return null;
	const out = Object.create(null);                                                   // no prototype: a symbol named __proto__ or constructor is plain data
	let dropped = 0;
	for (const name of names) {
		const q = body.quotes[name];
		if (!SYMBOL.test(name) || !q || typeof q !== "object") { dropped += 1; continue; }
		const row = {};
		for (const k of NUMBERS) if (typeof q[k] === "number" && Number.isFinite(q[k])) row[k] = q[k];
		for (const k of WINDOW) if (typeof q[k] === "number" && Number.isFinite(q[k]) && q[k] > 0) row[k] = q[k];
		const depth = q.d === undefined ? null : cleanDepth(q.d);                    // five levels a side, re-checked; a malformed book is dropped and the quote kept
		if (depth) row.d = depth;
		if (typeof q.t === "string" && q.t.length <= 40) row.t = q.t;                // the exchange's timestamp, shown as is
		if (typeof q.s === "string" && SEGMENTS.has(q.s)) row.s = q.s;               // what kind of instrument: index, stock, future, option, MCX, currency
		if (typeof q.e === "string" && isDate(q.e)) row.e = q.e;                       // a future's contract expiry: the name (CRUDEOIL-MCX) moves to the next month at expiry, so a paper position records which contract it holds
		if (!("ltp" in row)) { dropped += 1; continue; }                               // a quote without a last price is not a quote
		out[name] = row;
	}
	if (!Object.keys(out).length) return null;
	if (body.src !== undefined && !(typeof body.src === "string" && PUSH_SOURCES.has(body.src))) return null;      // a push that names a feed must name one that pushes: never the polled one, never an unknown code
	return { quotes: out, dropped, ...(body.src !== undefined ? { src: body.src } : {}) };
}

// What the Kotak poller is told to fetch: [{n: name, s: segment, g: Kotak segment, t: token or index name, one?}] and the option chains [{u, x, e}]. Anything malformed is skipped.
const isDate = (e) => {                                                                // a real calendar date: not 2026-13-99 (which would throw below), not 2026-02-30
	if (typeof e !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(e)) return false;
	const d = new Date(e + "T00:00:00Z");
	return !Number.isNaN(d.getTime()) && d.toISOString().slice(0, 10) === e;
};
export function cleanUniverse(b) {
	if (!b || typeof b !== "object") return null;
	const quotes = [], chains = [], names = new Set(), seenChain = new Set();
	for (const q of Array.isArray(b.quotes) ? b.quotes.slice(0, 3000) : []) {
		if (!q || typeof q !== "object" || typeof q.n !== "string" || typeof q.t !== "string" || typeof q.s !== "string" || typeof q.g !== "string") continue;
		if (!SYMBOL.test(q.n) || !SEGMENTS.has(q.s) || !SEG_KOTAK.has(q.g) || !/^[A-Za-z0-9 &_.-]{1,40}$/.test(q.t) || names.has(q.n)) continue;      // one entry per name: a name asked for twice would defeat the freshness rule
		names.add(q.n);
		quotes.push({ n: q.n, s: q.s, g: q.g, t: q.t, ...(q.one === true ? { one: true } : {}) });
	}
	for (const c of Array.isArray(b.chains) ? b.chains.slice(0, 400) : []) {
		if (!c || typeof c.u !== "string" || typeof c.x !== "string" || !/^[A-Za-z0-9&_-]{1,24}$/.test(c.u) || !SEG_KOTAK.has(c.x) || !isDate(c.e)) continue;
		if (c.n !== undefined && !(Number.isInteger(c.n) && c.n >= 1 && c.n <= 10)) continue;          // a keep-count that is not a small integer is a malformed chain, not an index chain that runs every cycle
		const k = `${c.u}|${c.e}`;                                                          // one chain per underlying and expiry, whatever exchange it claims: two would update the same option names from two answers
		if (!seenChain.has(k)) { seenChain.add(k); chains.push({ u: c.u, x: c.x, e: c.e, ...(Number.isInteger(c.n) && c.n >= 1 && c.n <= 10 ? { n: c.n } : {}) }); }
	}
	if (!quotes.length && !chains.length) return null;
	const count = Math.min(30, Math.max(1, Math.trunc(Number(b.count)) || 10));
	return { asof: isDate(b.asof) ? b.asof : null, quotes, chains, count };
}

// The Worker's own clock (wrangler cron, every 10 minutes in the session) re-arms the poller if its alarm was ever lost.
export async function armLive(env) {
	if (!configured(env) || !String(env.KOTAK_CONSUMER_KEY || "").trim()) return false;
	await env.LIVE.get(env.LIVE.idFromName("board")).fetch("https://live/arm", { method: "POST" });
	return true;
}

// Should the Worker's own cron ask GitHub to rebuild the universe? Yes when the poller is on, it is a weekday between 08:00 and the close, the universe is not today's,
// and the last request was over 40 minutes ago (so a failing build is retried, not hammered).
export async function needsUniverse(env) {
	if (!configured(env) || !String(env.KOTAK_CONSUMER_KEY || "").trim()) return false;
	const r = await env.LIVE.get(env.LIVE.idFromName("board")).fetch("https://live/needs-universe", { method: "POST" });
	return !!(await r.json()).need;
}

export async function handleLive(request, env) {
	const url = new URL(request.url);
	const isPaper = url.pathname.startsWith("/paper/"), isNews = url.pathname === "/news" || url.pathname === "/news/ingest" || url.pathname === "/news/intel" || url.pathname === "/news/intel/ingest";
	if (!url.pathname.startsWith("/live/") && !isPaper && !isNews) return null;
	if (!configured(env)) {
		let why;
		try { why = whyOff(env); } catch (e) { /* the diagnosis is a courtesy: the 503 is what matters, and it always returns */ }
		return reply(503, { error: "the live view is not switched on", ...(why ? { why } : {}) });
	}
	const stub = env.LIVE.get(env.LIVE.idFromName("board"));
	if (isPaper) return handlePaper(request, env, url, stub);
	if (isNews) return handleNews(request, env, url, stub);
	if (url.pathname === "/live/alerts") return handleAlerts(request, env, stub);
	if (url.pathname === "/live/mcxhist" || url.pathname === "/live/mcxhist/ingest") return handleMcxHist(request, env, url, stub);
	if (url.pathname === "/live/ingest") {
		if (request.method !== "POST") return reply(405, { error: "POST only" });
		if (!(await same(bearer(request), String(env.LIVE_INGEST_TOKEN).trim()))) return reply(401, { error: "no" });
		const declared = Number(request.headers.get("content-length"));
		if (Number.isFinite(declared) && declared > MAX_BODY) return reply(413, { error: "too large" });     // before the body is read
		const raw = await readCapped(request, MAX_BODY);                                                     // bytes, and the stream stops at the cap whatever the headers say
		if (raw === null) return reply(413, { error: "too large" });
		let body;
		try { body = JSON.parse(raw); } catch (e) { return reply(400, { error: "not JSON" }); }
		const cleaned = clean(body);
		if (!cleaned) return reply(400, { error: "not a snapshot" });
		return stub.fetch("https://live/push", { method: "POST", body: JSON.stringify(cleaned) });
	}
	if (url.pathname === "/live/universe") {                                         // what the Kotak poller asks for: built daily by quantdesk/data/kotak_universe.py
		if (request.method !== "POST") return reply(405, { error: "POST only" });
		if (!(await same(bearer(request), String(env.LIVE_INGEST_TOKEN).trim()))) return reply(401, { error: "no" });
		const declared = Number(request.headers.get("content-length"));
		if (Number.isFinite(declared) && declared > MAX_BODY) return reply(413, { error: "too large" });
		const raw = await readCapped(request, MAX_BODY);
		if (raw === null) return reply(413, { error: "too large" });
		let body;
		try { body = JSON.parse(raw); } catch (e) { return reply(400, { error: "not JSON" }); }
		const universe = cleanUniverse(body);
		if (!universe) return reply(400, { error: "not a universe" });
		return stub.fetch("https://live/universe", { method: "POST", body: JSON.stringify(universe) });
	}
	if (url.pathname === "/live/health") {
		if (request.method !== "GET") return reply(405, { error: "GET only" });
		if (!(await same(bearer(request), String(env.LIVE_READ_TOKEN).trim()))) return reply(401, { error: "no" });
		return stub.fetch("https://live/health");
	}
	if (url.pathname === "/live/snapshot") {
		if (request.method !== "GET") return reply(405, { error: "GET only" });
		if (!(await same(bearer(request), String(env.LIVE_READ_TOKEN).trim()))) return reply(401, { error: "no" });
		return stub.fetch("https://live/snapshot");
	}
	if (url.pathname === "/live/series") {
		if (request.method !== "GET") return reply(405, { error: "GET only" });
		if (!(await same(bearer(request), String(env.LIVE_READ_TOKEN).trim()))) return reply(401, { error: "no" });
		const name = url.searchParams.get("name") || "";
		if (!SYMBOL.test(name)) return reply(400, { error: "not an instrument name" });
		return stub.fetch("https://live/series?name=" + encodeURIComponent(name));
	}
	if (url.pathname === "/live/positioning") {                                       // MarketLens: the day's positioning, a row a minute (posbook.js)
		if (request.method !== "GET") return reply(405, { error: "GET only" });
		if (!(await same(bearer(request), String(env.LIVE_READ_TOKEN).trim()))) return reply(401, { error: "no" });
		const name = url.searchParams.get("name") || "";
		if (name && !SYMBOL.test(name)) return reply(400, { error: "not an instrument name" });
		return stub.fetch("https://live/positioning" + (name ? "?name=" + encodeURIComponent(name) : ""));
	}
	if (url.pathname === "/live/candles") {
		if (request.method !== "GET") return reply(405, { error: "GET only" });
		if (!(await same(bearer(request), String(env.LIVE_READ_TOKEN).trim()))) return reply(401, { error: "no" });
		const name = url.searchParams.get("name") || "", since = url.searchParams.get("since") || "";
		if (!SYMBOL.test(name)) return reply(400, { error: "not an instrument name" });
		if (since && !/^\d{1,9}$/.test(since)) return reply(400, { error: "since is a whole number of minutes" });
		return stub.fetch("https://live/candles?name=" + encodeURIComponent(name) + (since ? "&since=" + since : ""));
	}
	return reply(404, { error: "no such live path" });
}

// /paper/*: the paper-order queue. The app (READ key) queues an order and sets the kill flag and reads the state; the runner (INGEST key) drains the queue, posts results and keeps the
// account. Each route takes exactly one of the two keys: the key that reads the board can queue a PAPER order, and cannot write a result or a state.
const PAPER_ROUTES = {
	"POST /paper/order": "read", "POST /paper/kill": "read",
	"GET /paper/queue": "ingest", "POST /paper/result": "ingest", "POST /paper/state": "ingest",
	"POST /paper/lab": "ingest", "GET /paper/lab": "ingest",             // AUTO v2's strategy record: the runner's alone
	"POST /paper/shadow": "ingest", "GET /paper/shadow": "ingest",       // AUTO v2's open shadow trades: the runner's alone
};
async function handlePaper(request, env, url, stub) {
	const route = request.method + " " + url.pathname;
	const need = PAPER_ROUTES[route] || (route === "GET /paper/state" ? (url.searchParams.get("full") === "1" ? "ingest" : "read") : null);
	if (!need) return reply(request.method === "GET" || request.method === "POST" ? 404 : 405, { error: "no such paper path" });
	if (!(await same(bearer(request), String(need === "read" ? env.LIVE_READ_TOKEN : env.LIVE_INGEST_TOKEN).trim()))) return reply(401, { error: "no" });
	let body;
	if (request.method === "POST") {
		const declared = Number(request.headers.get("content-length"));
		if (Number.isFinite(declared) && declared > PAPER_MAX_BODY) return reply(413, { error: "too large" });
		const raw = await readCapped(request, PAPER_MAX_BODY);
		if (raw === null) return reply(413, { error: "too large" });
		try { body = JSON.parse(raw); } catch (e) { return reply(400, { error: "not JSON" }); }
		if (route === "POST /paper/order" && !cleanOrder(body)) return reply(400, { error: "not a valid order" });
		if (route === "POST /paper/result" && !cleanResult(body)) return reply(400, { error: "not a valid result" });
		if (route === "POST /paper/lab" && !(body && typeof body.lab === "string" && body.lab.length <= MAX_LAB)) return reply(400, { error: "not a valid strategy record" });
		if (route === "POST /paper/shadow" && !(body && typeof body.shadow === "string" && body.shadow.length <= MAX_SHADOW)) return reply(400, { error: "not a valid shadow book" });
		let okState = true;
		if (route === "POST /paper/state") { try { okState = !!cleanState(body); } catch (e) { okState = false; } }                    // absurdly deep nesting is a refusal, not an error
		if (!okState) return reply(400, { error: "not a valid state" });
	}
	let fwd;
	try { fwd = body !== undefined ? JSON.stringify(body) : undefined; } catch (e) { return reply(400, { error: "not valid" }); }      // absurdly deep nesting parses but cannot be written back out
	return stub.fetch("https://live" + url.pathname + url.search, { method: request.method, ...(fwd !== undefined ? { body: fwd } : {}) });
}
// /news and /news/ingest: the news digest (news.js); /news/intel and /news/intel/ingest: MarketLens's live cards for those headlines
// (marketlens/news/live.py). The jobs (INGEST key) send them; the app (READ key) reads them. Public headlines and labels only.
async function handleNews(request, env, url, stub) {
	const route = request.method + " " + url.pathname;
	const need = route === "POST /news/ingest" || route === "POST /news/intel/ingest" ? "ingest" : route === "GET /news" || route === "GET /news/intel" ? "read" : null;
	if (!need) return reply(request.method === "GET" || request.method === "POST" ? 404 : 405, { error: "no such news path" });
	if (!(await same(bearer(request), String(need === "read" ? env.LIVE_READ_TOKEN : env.LIVE_INGEST_TOKEN).trim()))) return reply(401, { error: "no" });
	let body;
	if (request.method === "POST") {
		const declared = Number(request.headers.get("content-length"));
		if (Number.isFinite(declared) && declared > NEWS_MAX_BODY) return reply(413, { error: "too large" });
		const raw = await readCapped(request, NEWS_MAX_BODY);
		if (raw === null) return reply(413, { error: "too large" });
		try { body = JSON.parse(raw); } catch (e) { return reply(400, { error: "not JSON" }); }
	}
	let fwd;
	try { fwd = body !== undefined ? JSON.stringify(body) : undefined; } catch (e) { return reply(400, { error: "not a valid digest" }); }      // absurdly deep nesting parses but cannot be written back out
	return stub.fetch("https://live" + url.pathname, { method: request.method, ...(fwd !== undefined ? { body: fwd } : {}) });
}
// /live/mcxhist: MCX daily history (mcxhist.js). The Fyers job (INGEST key) writes it; the app (READ key) reads it. Licensed data,
// so it is served only to the owner's key, never cached at the edge.
const MCXHIST_MAX_BODY = 100000;
async function handleMcxHist(request, env, url, stub) {
	const route = request.method + " " + url.pathname;
	const need = route === "POST /live/mcxhist/ingest" ? "ingest" : route === "GET /live/mcxhist" ? "read" : null;
	if (!need) return reply(request.method === "GET" || request.method === "POST" ? 404 : 405, { error: "no such history path" });
	if (!(await same(bearer(request), String(need === "read" ? env.LIVE_READ_TOKEN : env.LIVE_INGEST_TOKEN).trim()))) return reply(401, { error: "no" });
	let body;
	if (request.method === "POST") {
		const declared = Number(request.headers.get("content-length"));
		if (Number.isFinite(declared) && declared > MCXHIST_MAX_BODY) return reply(413, { error: "too large" });
		const raw = await readCapped(request, MCXHIST_MAX_BODY);
		if (raw === null) return reply(413, { error: "too large" });
		try { body = JSON.stringify(JSON.parse(raw)); } catch (e) { return reply(400, { error: "not JSON" }); }
	}
	const inner = "https://live" + url.pathname.replace("/live", "") + url.search;
	return stub.fetch(inner, { method: request.method, ...(body !== undefined ? { body } : {}) });
}
// MarketLens alerts from the app, with the owner's READ key: GET the rules and the recent log, PUT the rules. The cron's own
// "sent" path is internal (the Worker reaches the object directly) and has no public route.
async function handleAlerts(request, env, stub) {
	if (request.method !== "GET" && request.method !== "PUT") return reply(405, { error: "GET or PUT" });
	if (!(await same(bearer(request), String(env.LIVE_READ_TOKEN).trim()))) return reply(401, { error: "no" });
	if (request.method === "GET") return stub.fetch("https://live/alerts/state");
	const raw = await readCapped(request, 20000);
	if (raw === null) return reply(413, { error: "too large" });
	let body;
	try { body = JSON.parse(raw); } catch (e) { return reply(400, { error: "not JSON" }); }
	return stub.fetch("https://live/alerts/rules", { method: "PUT", body: JSON.stringify({ rules: body && body.rules }) });
}
const NEWS_MAX_BODY = 200000;
const PAPER_MAX_BODY = 1300000;           // a saved account is up to MAX_CHUNKS x CHUNK characters

const round1 = (x) => Math.round(x * 10) / 10;
const round2 = (x) => Math.round(x * 100) / 100;
// Did the instrument MOVE? Compare only what both updates carry: a chain row has no book and a quote row has one, so a missing field is not a change (otherwise an option covered
// by both would look new every cycle). The book counts when both have one.
const MOVED = ["ltp", "vol", "oi"];
const sameQuote = (a, b) => {
	for (const k of MOVED) if (k in a && k in b && a[k] !== b[k]) return false;
	if ("bid" in a && "bid" in b && (a.bid !== b.bid || a.ask !== b.ask || a.bid_qty !== b.bid_qty || a.ask_qty !== b.ask_qty)) return false;
	return true;
};
// An option's name carries its expiry (NIFTY12NOV2624500CE: 12 Nov 2026). From the day after it, the contract is gone: the expiry day itself is still traded.
const OPT_EXPIRY = /^.+?(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d{2})\d+(?:\.\d+)?(?:CE|PE)$/;
const MONTH = { JAN: 1, FEB: 2, MAR: 3, APR: 4, MAY: 5, JUN: 6, JUL: 7, AUG: 8, SEP: 9, OCT: 10, NOV: 11, DEC: 12 };
const AGREE_KEYS = ["cycles", "both", "disagree", "opt_both", "opt_disagree", "worst_cycle_pct", "first_at", "last_at"];
function cleanDay(d) {
	if (!d || typeof d !== "object" || !/^\d{4}-\d{2}-\d{2}$/.test(String(d.day))) return null;
	const out = { day: d.day };
	for (const k of AGREE_KEYS) { const v = Number(d[k]); out[k] = Number.isFinite(v) && v >= 0 ? v : 0; }
	out.peak = { z: {}, k: {} };
	if (d.peak && d.peak.a && typeof d.peak.a === "object") out.peak.a = {};           // Angel One's bucket, kept once it exists (it was dropped on each restore)
	for (const src of ["z", "a", "k"]) {
		if (!out.peak[src]) continue;
		for (const [g, n] of Object.entries(d.peak && d.peak[src] && typeof d.peak[src] === "object" ? d.peak[src] : {})) if (/^[a-z]{1,6}$/.test(g) || g === "other") { const v = Number(n); if (Number.isFinite(v) && v >= 0) out.peak[src][g] = v; }
	}
	return out;
}
export function cleanAgree(raw) {                       // storage is not trusted: a malformed tally is dropped, not shown
	if (!raw || typeof raw !== "object") return null;
	const today = cleanDay(raw.today), days = {};
	for (const [k, v] of Object.entries(raw.days && typeof raw.days === "object" ? raw.days : {})) { const c = cleanDay(v); if (c && c.day === k) days[k] = c; }
	return today || Object.keys(days).length ? { today, days } : null;
}

export function expiredOption(name, today) {          // today: the IST date as yyyymmdd
	const m = OPT_EXPIRY.exec(name);
	return !!m && (2000 + Number(m[3])) * 10000 + MONTH[m[2]] * 100 + Number(m[1]) < today;
}
const STALE_MS = 4 * 86400e3;               // a quote not seen for 4 days is dropped (expired contracts must not fill the board for good); shorter would empty the board over a weekend, when the last prices are worth showing, aged
const FIRST_SEEN_MS = 12 * 3600e3;          // Kotak's own timestamp dates a first-seen price only if it is within this of now

// ---- the board in storage: BOARD_SHARDS keys, each {q: {name: {src: quote}}, d: {name: {src, at, b, a}}} ------------------------------------------------------------------------
export const BOARD_SHARDS = 32;
const BOARD_MAX_CHARS = 120000;                                                   // a shard is kept under 128 KiB whatever the storage backend allows
export const boardKeys = () => Array.from({ length: BOARD_SHARDS }, (_, i) => `brd:${i}`);
export function boardShard(name) {
	let h = 5381;
	for (let i = 0; i < name.length; i++) h = (((h << 5) + h) + name.charCodeAt(i)) >>> 0;
	return h % BOARD_SHARDS;
}
const goodAt = (at, now) => typeof at === "number" && Number.isFinite(at) && at > 0 && at <= now + 60000;

// The Durable Object: per instrument, the latest quote of each source and when it arrived. The board and the order books are KEPT IN STORAGE too (13 Nov 2026), in BOARD_SHARDS
// shards written with the chart series every five minutes, only the shards that changed: before that they were memory only, so an eviction after the close, or the redeploy every
// merge to main makes, left the app with nothing until the next open ("why does this whole app show nothing when markets are closed?", owner, 13 Nov 2026). Read back on start,
// every quote re-checked as a push is and every book as cleanDepth checks it, each with its own arrival time: after hours the app shows the last prices, aged, never as live. A quote keeps its own arrival time: Kite's is the moment a new tick arrives, Kotak's is refreshed only when its price, volume or
// book CHANGED, so a quiet instrument, a holiday or a dead feed grows an age instead of looking live. Age is the relay's, not the exchange's.
export class LiveBoard {
	constructor(state, env) {
		this.state = state;
		this.env = env || {};
		this.quotes = new Map();                    // name -> {z?: quote, k?: quote}, each with `at`
		this.news = new NewsBook(state);            // the news digest (news.js)
		this.mcxhist = new McxHistBook(state);      // MCX daily history for MarketLens (mcxhist.js)
		this.pos = new PosBook();                    // MarketLens: positioning through the day, a row a minute (posbook.js)
		this.alerts = new AlertBook(state);         // MarketLens alerts: the owner's rules and what was sent today (alertbook.js)
		this.book = new PaperBook(state);           // the paper-order queue and account (paper.js): same object, its own storage keys
		this.series = new Series();                 // one close a minute per instrument, for the app's chart (series.js); stored in shards
		this.candles = new Candles();               // today's one-minute candles of everything but options (candles.js); stored in shards
		this.candleSrc = new Map();                 // name -> {src, at}: the feed drawing its candles now (two feeds' volume counters must never be mixed in one chart)
		this.depth = new Map();                     // name -> {src, at, b, a}: the latest order book a feed sent, five levels a side; kept in the board shards
		this.boardDirty = new Set();                // board shards changed since the last flush
		this.routes = parseRoutes(this.env.FEED_ROUTES);      // which feed is shown for which kind of instrument (routes.js); null = the freshest of any
		this.lastFlush = 0;
		this.seq = 0;
		this.now = () => Date.now();
		this.fetchFn = null;                        // test hooks for the Kotak poller
		this.sleepFn = null;
		this.universe = null;
		this.cursor = 0;
		this.lastPrune = 0;
		this.lastEvictEmpty = 0;                    // when a full board last found nothing old enough to make room (it looks again a minute later, not on every refused name)
		this.boardStat = { refused: 0, evicted: 0, hourFrom: 0, hourRefused: 0 };     // audit K-18: every refusal is counted and shown in /live/health (the watchdog reads it)
		this.k = { status: "off", cycles: 0, calls_ok: 0, calls_failed: 0, last_ok: null, last_error: null, errors: {}, consecutive_failed: 0, consecutive_auth: 0, last_rate: 0, refused: 0, pruned: 0, total_calls: 0 };
		this.agree = null;                          // today's Kite-vs-Kotak tally (see tally()); the finished days are kept in this.agreeDays
		this.agreeDays = {};
		this.ready = state.blockConcurrencyWhile(async () => {
			const u = cleanUniverse(await state.storage.get("universe"));                    // re-validated on every reload: storage is not trusted either
			if (u) this.universe = u;
			try { this.series.load(await state.storage.get(shardKeys())); } catch (e) { /* no chart history: the board still starts */ }
			try { await this.pos.load(state.storage); } catch (e) { /* no positioning rows: the day builds again from here */ }
			try { this.candles.load(await state.storage.get(candleKeys())); } catch (e) { /* no candles yet today: they build again from here */ }
			try { this.loadBoard(await state.storage.get(boardKeys()), this.now()); } catch (e) { /* no stored board: it fills again as instruments tick */ }
			try {                                                                            // the tally survives an eviction or a deploy: a restart must not cost the day its number
				const ag = cleanAgree(await state.storage.get("agree"));
				if (ag) { this.agree = ag.today; this.agreeDays = ag.days; }
			} catch (e) { /* the day's tally starts again from here */ }
			try {                                                                            // the rebuild throttle survives an eviction or a deploy; it can never cost the live view
				const la = await state.storage.get("lastAsk");
				if (typeof la === "number" && Number.isFinite(la)) this.lastAsk = la;
			} catch (e) { /* the in-memory throttle starts empty */ }
		});
	}

	// Kotak polls only with its key AND while KOTAK_POLL is not "off" (owner, 30 Nov 2026: Angel One, not Kotak, is the second source; 4 Dec 2026, owner:
	// "keep Kotak as backup", so it stays on as the last resort). Positions and the agreement tally do not depend on it: they also run from Kite's pushes.
	kotakConfigured() { return String(this.env.KOTAK_CONSUMER_KEY || "").trim().length >= 10 && String(this.env.KOTAK_POLL || "on").trim().toLowerCase() !== "off"; }

	// Drop what has not been seen for 4 days (an expired weekly option, a retired symbol), so the board cannot fill for good. A weekend's last prices stay, showing their age.
	prune(now) {
		this.lastPrune = now;
		let gone = 0;
		const today = Number(istParts(now).date.replace(/-/g, ""));
		for (const [name, e] of this.quotes) {
			if (expiredOption(name, today)) { this.quotes.delete(name); this.depth.delete(name); this.candleSrc.delete(name); this.boardDirty.add(boardShard(name)); gone += 1; continue; }        // an expired contract has no price to show, and at a roll its names must not keep the room the next expiry needs
			for (const s of Object.keys(e)) if (now - e[s].at > STALE_MS) { delete e[s]; this.boardDirty.add(boardShard(name)); }
			if (!Object.keys(e).length) { this.quotes.delete(name); this.depth.delete(name); this.candleSrc.delete(name); this.boardDirty.add(boardShard(name)); gone += 1; }
		}
		for (const [name, d] of this.depth) if (now - d.at > DEPTH_KEEP_MS) { this.depth.delete(name); this.boardDirty.add(boardShard(name)); }
		this.k.pruned += gone;
		this.series.prune(now);
		this.candles.prune(now);
		return gone;
	}

	// A full board makes room from the names no feed has refreshed for EVICT_AGE_MS, the oldest first (audit K-18). Returns how many went.
	evict(now) {
		const old = [];
		for (const [name, e] of this.quotes) {
			let at = 0;
			for (const s of Object.keys(e)) at = Math.max(at, e[s].at);
			if (now - at >= EVICT_AGE_MS) old.push([at, name]);
		}
		if (!old.length) { this.lastEvictEmpty = now; return 0; }
		old.sort((x, y) => x[0] - y[0]);
		const n = Math.min(EVICT_BATCH, old.length);
		for (let i = 0; i < n; i++) {
			const name = old[i][1];
			this.quotes.delete(name); this.depth.delete(name); this.candleSrc.delete(name); this.boardDirty.add(boardShard(name));
		}
		this.boardStat.evicted += n;
		return n;
	}

	refuse(now) {
		const b = this.boardStat;
		b.refused += 1;
		if (now - b.hourFrom >= 3600e3) { b.hourFrom = now; b.hourRefused = 0; }
		b.hourRefused += 1;
	}

	put(name, src, q, onlyIfChanged) {
		const now = this.now();
		if (expiredOption(name, Number(istParts(now).date.replace(/-/g, "")))) return false;        // an old universe or a recorder cannot put an expired contract back (it would show until the next prune)
		let e = this.quotes.get(name);
		if (!e) {
			if (this.quotes.size >= MAX_TOTAL && !(now - this.lastPrune > 60000 && this.prune(now) > 0) && !(now - this.lastEvictEmpty > 60000 && this.evict(now) > 0)) {
				this.refuse(now);                                                       // full of names refreshed in the last 6 hours: refused, counted and shown
				return false;
			}
			e = {};
			this.quotes.set(name, e);
		}
		const { lst, hi, lo, d, ...quote } = q;
		const prev = e[src];
		this.boardDirty.add(boardShard(name));
		if (prev && onlyIfChanged && sameQuote(prev, quote)) { e[src] = { ...prev, ...quote, at: prev.at }; return true; }     // unchanged: it keeps its arrival time, and any field it lacked
		let at = now;
		if (!prev && Number.isFinite(lst)) at = Math.min(now, Math.max(lst, now - FIRST_SEEN_MS));      // first sight of a price Kotak itself dates: a last-known price is as old as it is
		e[src] = { ...quote, at };
		this.series.add(name, now, quote.ltp);
		const seg = this.label(e), route = this.routes ? this.routes[seg] : undefined;
		const leads = (cur) => !(cur && cur.src !== src && now - cur.at <= FRESH_S * 1000 && rank(cur.src, route) <= rank(src, route));      // false while another feed, alive and at least as preferred, already holds it
		if (!(route && !route.includes(src))) {                                             // a feed that is not shown for this kind draws neither its chart nor its book
			if (!isOpt(seg) && !OPT_EXPIRY.test(name)) {                                  // options keep the line chart (series.js): thousands of contracts, most of them quiet
				const cur = this.candleSrc.get(name);
				if (leads(cur)) { this.candleSrc.set(name, { src, at: now }); this.candles.add(name, now, { ltp: quote.ltp, hi, lo, vol: quote.vol }, !!cur && cur.src !== src); }
			}
			if (d && (this.depth.has(name) || this.depth.size < MAX_DEPTH) && leads(this.depth.get(name))) { this.depth.set(name, { src, at: now, b: d.b, a: d.a }); this.boardDirty.add(boardShard(name)); }
		}
		return true;
	}

	// What kind of instrument a row is: one label per instrument, Kite's first, so a row cannot hop between filters (or between routes) as feeds come and go.
	label(e) {
		if (e.z && e.z.s) return e.z.s;
		if (e.k && e.k.s) return e.k.s;
		for (const s of Object.keys(e)) if (e[s].s) return e[s].s;
		return undefined;
	}

	// One instrument's page: today's candles (from `since` on) and its order book. The book carries its own age: the app dims an old one.
	instrument(name, since, now) {
		const d = this.depth.get(name), c = this.candleSrc.get(name);
		return { name, ...this.candles.view(name, since), prev_close: this.series.view(name).prev_close, candle_src: c ? c.src : null,
			depth: d ? { b: d.b, a: d.a, src: d.src, age_s: round1(Math.max(0, (now - d.at) / 1000)) } : null };
	}

	async arm() {
		if (!this.kotakConfigured()) return;
		const cur = await this.state.storage.getAlarm();
		if (cur === null || cur === undefined) await this.state.storage.setAlarm(this.now() + 1000);
	}

	// Always re-arms itself, whatever happened (a poller that dies on one bad answer would be the failure this exists to remove), except when the key has been removed.
	// Backs off when Kotak refuses the key (a minute, doubling to 15) or rate-limits (15 s), so a bad key is not hammered all session.
	async alarm() {
		await this.ready;
		const t0 = this.now();
		let delay = 60000, rearm = true;
		try {
			this.prune(t0);
			this.recordPositions(t0);
			await this.maybeFlush(t0);
			if (!this.kotakConfigured()) { this.k.status = "off"; rearm = false; }
			else if (!this.universe) this.k.status = "no universe";
			else if (!inSession(t0)) this.k.status = "idle";
			else {
				delay = 5000;
				await this.cycle();
				if (this.k.consecutive_auth > 0) delay = Math.min(900000, 60000 * 2 ** Math.min(this.k.consecutive_auth - 1, 4));
				else if (this.k.last_rate > 0) delay = 15000;
			}
		} catch (e) {
			this.k.last_error = "cycle failed";
			this.k.status = "down";
		} finally {
			if (rearm) try { await this.state.storage.setAlarm(this.now() + Math.max(500, delay - (this.now() - t0))); } catch (e) { /* the next request or the cron re-arms it */ }
		}
	}

	async cycle() {
		const k = this.k;
		const poller = new KotakPoller({ key: this.env.KOTAK_CONSUMER_KEY, fetchFn: this.fetchFn || undefined, now: this.now, sleepFn: this.sleepFn || undefined, gapMs: k.gap_ms || MIN_GAP_MS });
		const r = await runCycle(poller, this.universe, this.cursor);
		this.cursor = r.next;
		k.gap_ms = nextGap(k.gap_ms || MIN_GAP_MS, r.errors.rate || 0);                       // Kotak's real rate, found from its own refusals
		k.calls_skipped = (k.calls_skipped || 0) + (r.skipped || 0);
		for (const [name, q] of r.updates) if (!this.put(name, "k", q, true)) k.refused += 1;      // a full board refuses new names: counted, and shown in /live/health
		k.consecutive_auth = r.errors.auth ? k.consecutive_auth + 1 : 0;
		k.last_rate = r.errors.rate || 0;
		k.cycles += 1; k.calls_ok += r.ok; k.calls_failed += r.failed; k.total_calls = r.total;
		for (const [kind, n] of Object.entries(r.errors)) k.errors[kind] = (k.errors[kind] || 0) + n;
		if (r.ok > 0) { k.last_ok = this.now(); k.consecutive_failed = 0; k.last_error = r.failed ? `${r.failed} of ${r.ok + r.failed} calls failed` : null; }
		else { k.consecutive_failed += 1; k.last_error = r.errors.auth ? "Kotak refused the key" : "no call succeeded"; }
		k.status = r.errors.auth ? "auth" : r.ok === 0 ? "down" : r.failed ? "degraded" : "ok";
		try { this.tally(this.now()); } catch (e) { /* a tally problem never costs the live view */ }
	}

	// How often the two brokers agree, kept per IST day: every Kotak cycle in the session counts the instruments for which BOTH sources are fresh (under FRESH_S) and how many of those
	// differ by more than a spread explains (TOL, the same rule as the "differ" flag). Counts only: no price, no name. The finished days stay for a week so a late reader still gets them.
	tally(now) {
		const day = istParts(now).date;
		if (!this.agree || this.agree.day !== day) {
			if (this.agree && this.agree.cycles > 0) this.agreeDays[this.agree.day] = this.agree;
			const keep = Object.keys(this.agreeDays).sort().slice(-7);
			this.agreeDays = Object.fromEntries(keep.map((d) => [d, this.agreeDays[d]]));
			this.agree = { day, cycles: 0, both: 0, disagree: 0, opt_both: 0, opt_disagree: 0, worst_cycle_pct: 0, first_at: now, last_at: now, peak: { z: {}, k: {} } };
		}
		const a = this.agree;
		let both = 0, dis = 0, ob = 0, od = 0;
		const fresh = { z: {}, a: {}, k: {} };                                              // names each source holds fresh, by segment (the wide universe arriving)
		for (const e of this.quotes.values()) {
			for (const src of ["z", "a", "k"]) if (e[src] && (now - e[src].at) / 1000 <= FRESH_S) { const g = /^[a-z]{1,6}$/.test(String(e[src].s)) ? e[src].s : "other"; fresh[src][g] = (fresh[src][g] || 0) + 1; }
			const b = backupOf(e, now);
			if (!b) continue;
			const opt = isOpt(e.z.s), bad = (Math.abs(e.z.ltp - b.ltp) / e.z.ltp) * 100 > (opt ? TOL.opt : TOL.other);
			both += 1; if (bad) dis += 1;
			if (opt) { ob += 1; if (bad) od += 1; }
		}
		for (const src of ["z", "a", "k"]) {                                                // the most names fresh in any one cycle (Angel One's bucket from its first fresh name)
			if (!a.peak[src] && !Object.keys(fresh[src]).length) continue;
			a.peak[src] = a.peak[src] || {};
			for (const [g, n] of Object.entries(fresh[src])) if (n > (a.peak[src][g] || 0)) a.peak[src][g] = n;
		}
		a.cycles += 1; a.both += both; a.disagree += dis; a.opt_both += ob; a.opt_disagree += od; a.last_at = now;
		if (both >= 20) a.worst_cycle_pct = Math.max(a.worst_cycle_pct, round2((dis / both) * 100));      // a cycle with a handful of pairs says nothing about the day
	}

	snapshot(now) {
		const quotes = Object.create(null);
		let newest = null;
		for (const [name, e] of this.quotes) {
			const have = Object.keys(e).map((src) => ({ src, age: Math.max(0, (now - e[src].at) / 1000) }));
			if (!have.length) continue;
			const label = this.label(e);                                                      // one label per instrument, Kite's first, so a row cannot hop between filters
			const use = pick(have, this.routes ? this.routes[label] : undefined, FRESH_S);    // the route's first fresh feed; with no route, the freshest (routes.js)
			const p = e[use], age = have.find((x) => x.src === use).age;
			const rest = have.filter((x) => x.src !== use), oh = rest.length ? freshest(rest) : null, o = oh ? e[oh.src] : null;
			const { at, ...rest0 } = p;
			const out = { ...rest0, age_s: round1(age), src: use };
			if (label) out.s = label;
			if (o) {
				const ao = oh.age;
				out.alt = { src: oh.src, ltp: o.ltp, age_s: round1(ao) };
				if (ao <= FRESH_S && age <= FRESH_S && p.ltp > 0 && o.ltp > 0) {
					const d = (Math.abs(p.ltp - o.ltp) / p.ltp) * 100;
					if (d > (isOpt(p.s) ? TOL.opt : TOL.other)) out.x = round2(d);          // the two brokers disagree by more than a spread can explain
					else {                                                                    // the other source fills what this one lacks, but never on a flagged row, and a bid and an ask only as a pair
						if (!("bid" in out) && !("ask" in out) && o.bid > 0 && o.ask >= o.bid) { out.bid = o.bid; out.ask = o.ask; for (const f of ["bid_qty", "ask_qty"]) if (f in o) out[f] = o[f]; }
						if (!("oi" in out) && "oi" in o) out.oi = o.oi;
					}
				}
			}
			quotes[name] = out;
			if (newest === null || age < newest) newest = age;
		}
		return { now, seq: this.seq, count: this.quotes.size, newest_age_s: newest === null ? null : round1(newest), quotes };
	}

	health(now) {
		const src = { z: { n: 0, newest: null }, k: { n: 0, newest: null } };
		let both = 0, disagree = 0;
		for (const e of this.quotes.values()) {
			for (const s of Object.keys(e)) {
				const a = (now - e[s].at) / 1000;
				if (!src[s]) src[s] = { n: 0, newest: null };
				src[s].n += 1;
				if (src[s].newest === null || a < src[s].newest) src[s].newest = a;
			}
			const b = backupOf(e, now);
			if (b) {
				both += 1;
				if ((Math.abs(e.z.ltp - b.ltp) / e.z.ltp) * 100 > (isOpt(e.z.s) ? TOL.opt : TOL.other)) disagree += 1;
			}
		}
		const k = this.k;
		return {
			now, names: this.quotes.size,
			board: { cap: MAX_TOTAL, names: this.quotes.size, refused: this.boardStat.refused, evicted: this.boardStat.evicted,         // since the Durable Object started
				refused_last_hour: now - this.boardStat.hourFrom < 3600e3 ? this.boardStat.hourRefused : 0 },
			kite: { n: src.z.n, newest_age_s: src.z.newest === null ? null : round1(src.z.newest) },
			kotak: { configured: this.kotakConfigured(), status: k.status, n: src.k.n, newest_age_s: src.k.newest === null ? null : round1(src.k.newest), last_ok_age_s: k.last_ok === null ? null : round1((now - k.last_ok) / 1000),
				cycles: k.cycles, consecutive_auth: k.consecutive_auth, calls_ok: k.calls_ok, calls_failed: k.calls_failed, calls_skipped: k.calls_skipped || 0, gap_ms: k.gap_ms || MIN_GAP_MS, planned_calls: k.total_calls, errors: k.errors, last_error: k.last_error, refused: k.refused, pruned: k.pruned,
				universe: this.universe ? { asof: this.universe.asof, quotes: this.universe.quotes.length, chains: this.universe.chains.length } : null },
			both, disagree,
			sources: Object.fromEntries(Object.entries(src).map(([c, x]) => [c, { name: SOURCES[c] || c, n: x.n, newest_age_s: x.newest === null ? null : round1(x.newest) }])),      // every feed on the board, by code
			routes: this.routes,                                                                  // which feed is shown for which kind of instrument; null = the freshest of any
			charts: { candle_names: this.candles.m.size, candles: this.candles.total, books: this.depth.size },
			agreement: { today: this.agree, days: this.agreeDays },
		};
	}

	// The board's changed shards to storage. A shard over BOARD_MAX_CHARS loses its books first, then its oldest quotes, in the stored copy only (rare: 6000 names over 32 shards).
	async flushBoard(storage) {
		if (!this.boardDirty.size) return 0;
		const todo = new Set(this.boardDirty);
		this.boardDirty.clear();
		const shards = new Map([...todo].map((i) => [i, { q: {}, d: {} }]));
		for (const [name, e] of this.quotes) { const o = shards.get(boardShard(name)); if (o) o.q[name] = e; }
		for (const [name, d] of this.depth) { const o = shards.get(boardShard(name)); if (o) o.d[name] = d; }
		let done = 0;
		for (const [i, o] of shards) {
			try {
				if (JSON.stringify(o).length > BOARD_MAX_CHARS) o.d = {};
				if (JSON.stringify(o).length > BOARD_MAX_CHARS) {
					const newest = (e) => Math.max(...Object.values(e).map((q) => q.at || 0));
					const names = Object.keys(o.q).sort((a, b) => newest(o.q[b]) - newest(o.q[a]));
					const keep = {};
					let size = 20;
					for (const n of names) { const len = JSON.stringify(o.q[n]).length + n.length + 4; if (size + len > BOARD_MAX_CHARS) break; keep[n] = o.q[n]; size += len; }
					o.q = keep;
				}
				if (Object.keys(o.q).length || Object.keys(o.d).length) await storage.put(`brd:${i}`, o); else await storage.delete(`brd:${i}`);
				done += 1;
			} catch (e) {
				this.boardDirty.add(i);
			}
		}
		return done;
	}

	// Read the stored board back. Storage is not trusted: each quote goes through clean() as a push would, each book through cleanDepth, every arrival time must be a real past time,
	// every feed code a known one, and the board's own limits hold. What is already in memory (a push that arrived first) is never overwritten.
	loadBoard(entries, now) {
		for (const v of entries instanceof Map ? entries.values() : Object.values(entries || {})) {
			if (!v || typeof v !== "object" || Array.isArray(v)) continue;
			for (const [name, e] of Object.entries(v.q && typeof v.q === "object" ? v.q : {})) {
				if (!SYMBOL.test(name) || !e || typeof e !== "object" || this.quotes.has(name) || this.quotes.size >= MAX_TOTAL) continue;
				const row = {};
				for (const [src, q] of Object.entries(e)) {
					if (!Object.prototype.hasOwnProperty.call(SOURCES, src) || !q || typeof q !== "object" || !goodAt(q.at, now) || now - q.at > STALE_MS) continue;
					const c = clean({ quotes: { [name]: q } });
					if (c && c.quotes[name]) { const { d: _d, hi: _h, lo: _l, ...plain } = c.quotes[name]; row[src] = { ...plain, at: q.at }; }
				}
				if (Object.keys(row).length) this.quotes.set(name, row);
			}
			for (const [name, d] of Object.entries(v.d && typeof v.d === "object" ? v.d : {})) {
				if (!SYMBOL.test(name) || !d || typeof d !== "object" || this.depth.has(name) || this.depth.size >= MAX_DEPTH || !this.quotes.has(name)) continue;
				if (!Object.prototype.hasOwnProperty.call(SOURCES, d.src) || !goodAt(d.at, now) || now - d.at > DEPTH_KEEP_MS) continue;
				const book = cleanDepth({ b: d.b, a: d.a });
				if (book) this.depth.set(name, { src: d.src, at: d.at, b: book.b, a: book.a });
			}
		}
	}

	// The chart series are written to storage at most every five minutes, and only the shards that changed (series.js). Never raises: a chart is not worth the board.
	async maybeFlush(now) {
		if (now - this.lastFlush < FLUSH_MS) return;
		this.lastFlush = now;
		try { await this.series.flush(this.state.storage); } catch (e) { /* the shards stay marked and the next flush tries again */ }
		try { await this.candles.flush(this.state.storage); } catch (e) { /* likewise */ }
		try { await this.flushBoard(this.state.storage); } catch (e) { /* the shards stay marked and the next flush tries again */ }
		try { await this.pos.maybeFlush(this.state.storage, now); } catch (e) { /* the rows stay marked and the next flush tries again */ }
		try { await this.state.storage.put("agree", { today: this.agree, days: this.agreeDays }); } catch (e) { /* the in-memory tally still stands */ }
	}

	// MarketLens's positioning rows: once a minute at most, from the board as it stands (posbook.js). Never raises: a chart is not worth the board.
	recordPositions(now) {
		if (Math.floor(now / 60000) === this.pos.lastMinute) return;
		try { this.pos.record(this.snapshot(now).quotes, now); } catch (e) { this.pos.lastMinute = Math.floor(now / 60000); }
	}

	async fetch(request) {
		await this.ready;
		const now = this.now();
		const url = new URL(request.url), path = url.pathname;
		if (now - this.lastPrune > 5 * 60000) this.prune(now);                                  // also when only Kite is pushing and no alarm runs
		this.recordPositions(now);
		if (!this.kotakConfigured() && Math.floor(now / 60000) !== this.tallyMinute) {         // with Kotak not polling, the agreement tally runs from Kite's pushes, once a minute
			this.tallyMinute = Math.floor(now / 60000);
			try { this.tally(now); } catch (e) { /* a tally problem never costs the live view */ }
		}
		await this.maybeFlush(now);
		await this.arm().catch(() => {});
		if (path === "/news" || path === "/news/ingest" || path === "/news/intel" || path === "/news/intel/ingest") return this.news.handle(request, url, now);   // the digest and its cards (news.js)
		if (path.startsWith("/alerts/")) return this.alerts.handle(request, url, now);           // MarketLens alerts (alertbook.js)
		if (path === "/mcxhist" || path === "/mcxhist/ingest") return this.mcxhist.handle(request, url, now);   // MCX daily history (mcxhist.js)
		if (path === "/positioning") return this.pos.handle(request, url, now);                 // the day's positioning (posbook.js)
		if (path.startsWith("/paper/")) return this.book.handle(request, url, now);              // the paper-order queue (paper.js)
		if (request.method === "POST" && path === "/push") {                                    // Kite, from the recorder
			const { quotes, dropped, src } = await request.json();
			const from = typeof src === "string" && PUSH_SOURCES.has(src) ? src : "z";            // no feed named: Kite, as before the board knew more than one pusher
			let added = 0, refused = 0;
			for (const [name, q] of Object.entries(quotes)) {
				if (this.put(name, from, q, false)) added += 1; else refused += 1;
			}
			this.seq += 1;
			return reply(200, { ok: true, seq: this.seq, n: added, refused, dropped: dropped || 0 });
		}
		if (request.method === "POST" && path === "/universe") {
			const u = await request.json();
			this.universe = u;
			this.cursor = 0;
			await this.state.storage.put("universe", u);
			await this.arm().catch(() => {});
			return reply(200, { ok: true, quotes: u.quotes.length, chains: u.chains.length, kotak: this.kotakConfigured() });
		}
		if (request.method === "POST" && path === "/arm") return reply(200, { ok: true });
		if (request.method === "POST" && path === "/needs-universe") {
			const t = istParts(now);
			const asked = this.lastAsk !== undefined && now >= this.lastAsk && now - this.lastAsk < 40 * 60000;          // a stored time from the future (a clock fault) does not block the request for good
			const need = this.kotakConfigured() && ((t.dow >= 1 && t.dow <= 5) || Object.prototype.hasOwnProperty.call(SPECIAL_SESSIONS, t.date)) && t.mins >= 8 * 60 && t.mins < 15 * 60 + 35
				&& !(this.universe && this.universe.asof === t.date) && !asked;
			if (need) {
				this.lastAsk = now;
				try { await this.state.storage.put("lastAsk", now); } catch (e) { /* the in-memory throttle still holds */ }
			}
			return reply(200, { need });
		}
		if (path === "/candles") {
			const name = url.searchParams.get("name") || "", since = Number(url.searchParams.get("since") || NaN);
			return reply(200, SYMBOL.test(name) ? this.instrument(name, since, now) : { name, candles: [], exact: false, prev_close: null, candle_src: null, depth: null });
		}
		if (path === "/series") {
			const name = url.searchParams.get("name") || "";
			return reply(200, { name, ...(SYMBOL.test(name) ? this.series.view(name) : { day: [], prev_close: null }) });
		}
		if (path === "/health") return reply(200, this.health(now));
		return reply(200, this.snapshot(now));
	}
}
