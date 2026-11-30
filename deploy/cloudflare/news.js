// The relay's news digest (docs/LIVE.md, "The news digest"): the day's market headlines as read by the desk's news engine (quantdesk/premarket/newsdigest.py), kept so the app can show them beside the live board.
//
//   POST /news/ingest  the news job (INGEST key)  the digest
//   GET  /news         the app (READ key)         the latest digest, with when the relay got it
//   POST /news/intel/ingest  MarketLens's live labeller (INGEST key)  the cards for the digest's event headlines (marketlens/news/live.py)
//   GET  /news/intel         the app (READ key)                        the latest cards
//
// PUBLIC headlines only: titles and https links, never article text; no price, no account, no secret. The relay validates the SHAPE of everything (the job is trusted no more than a browser would be), keeps ONE digest
// (the newest replaces the last), cuts it to a size that fits a stored value even with wide characters, and answers 503 when storage cannot be read rather than treating that as "no news".

export const MAX_ITEMS = 80;
export const MAX_CHARS = 60000;                // of JSON: far under a Durable Object value's 128 KiB even at two bytes a character
const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/;
const SYMBOL = /^[A-Z0-9][A-Z0-9&-]{1,19}$/;
const LINK = /^https:\/\/[^\s<>"'\\@\u0000-\u001f\u007f-\u009f\u200e\u200f\u202a-\u202e\u2066-\u2069]{4,500}$/;       // no spaces, no userinfo (@), no control or direction-changing characters
const CTRL = /[\u0000-\u001f\u007f-\u009f\u2028\u2029\u200e\u200f\u202a-\u202e\u2066-\u2069]/g;
const isStr = (x) => typeof x === "string";
const str = (x, max) => (typeof x === "string" ? x.replace(CTRL, " ").replace(/\s+/g, " ").trim().slice(0, max) : "");
const num = (x, lo, hi) => (typeof x === "number" && Number.isFinite(x) && x >= lo && x <= hi ? x : null);

export function cleanItem(r) {
	if (!r || typeof r !== "object" || Array.isArray(r)) return null;
	const title = str(r.title, 220);
	if (!title || !isStr(r.id) || !/^[0-9a-f]{12}$/.test(r.id) || !isStr(r.ts) || !ISO.test(r.ts)) return null;
	const tone = num(r.tone, -1, 1), novelty = num(r.novelty, 0, 1);
	if (tone === null) return null;
	const sources = (Array.isArray(r.sources) ? r.sources : []).map((s) => str(s, 40)).filter(Boolean).slice(0, 6);
	return {
		id: r.id, ts: r.ts, source: str(r.source, 40), sources: sources.length ? sources : [str(r.source, 40)].filter(Boolean), title,
		link: typeof r.link === "string" && LINK.test(r.link) ? r.link : "", tone, tone_from: r.tone_from === "surprise" ? "surprise" : "words",
		impact: ["low", "medium", "high"].includes(r.impact) ? r.impact : "low", recap: r.recap === true, event: isStr(r.event) && /^[a-z][a-z _-]{0,23}$/i.test(r.event) ? r.event : "general",
		novelty: novelty === null ? 1 : novelty, symbols: (Array.isArray(r.symbols) ? r.symbols : []).filter((s) => typeof s === "string" && SYMBOL.test(s)).slice(0, 8),
	};
}

// The event watch (quantdesk/premarket/newsdigest.py event_watch): at most six active events, each re-checked field by field.
export function cleanEvents(list) {
	const out = [];
	for (const e of Array.isArray(list) ? list.slice(0, 6) : []) {
		if (!e || typeof e !== "object" || Array.isArray(e) || !isStr(e.type) || !/^[a-z][a-z_]{0,23}$/.test(e.type)) continue;
		const sev = num(e.severity, 0, 1000), tone = num(e.tone, -1, 1);
		if (sev === null || tone === null || !["watch", "high"].includes(e.level)) continue;
		out.push({ type: e.type, severity: sev, level: e.level, tone, n: Number.isInteger(e.n) && e.n >= 0 && e.n <= 1000 ? e.n : 0,
			top: (Array.isArray(e.top) ? e.top : []).map((t) => str(t, 140)).filter(Boolean).slice(0, 3), kind: isStr(e.kind) && /^[a-z][a-z_]{0,23}$/.test(e.kind) ? e.kind : null });
	}
	return out;
}

// The digest as the relay keeps it: a fresh object of known fields, newest first, cut (oldest first) until it fits.
export function cleanDigest(b) {
	if (!b || typeof b !== "object" || Array.isArray(b) || b.v !== 1 || !isStr(b.asof) || !ISO.test(b.asof) || !Array.isArray(b.items)) return null;
	const items = b.items.map(cleanItem).filter(Boolean).sort((x, y) => (x.ts < y.ts ? 1 : x.ts > y.ts ? -1 : 0)).slice(0, MAX_ITEMS);
	const sources = {};
	for (const [k, v] of Object.entries(b.sources && typeof b.sources === "object" && !Array.isArray(b.sources) ? b.sources : {}).slice(0, 20)) { const kk = str(k, 40), vv = str(v, 60); if (kk && vv) sources[kk] = vv; }
	const out = { v: 1, asof: b.asof, sources, items, events: cleanEvents(b.events) };
	while (out.items.length > 1 && JSON.stringify(out).length > MAX_CHARS) out.items.pop();
	out.n = out.items.length;
	return out.items.length && JSON.stringify(out).length <= MAX_CHARS ? out : null;
}

// ---- the live cards (marketlens/news/live.py): every field checked, numbers bounded, strings cut; anything else is dropped
export const MAX_CARDS = 40;
export const MAX_INTEL_CHARS = 100000;         // of JSON: under a Durable Object value's 128 KiB
const KIND = /^[a-z][a-z_]{1,39}$/;
const LEVEL = ["low", "medium", "high", "critical"];
const fin = (x, lo, hi) => num(x, lo, hi);
const r4 = (x, lo, hi) => { const v = fin(x, lo, hi); return v === null ? null : Math.round(v * 10000) / 10000; };
const pick = (o, spec) => { const out = {}; for (const [k, [lo, hi]] of Object.entries(spec)) { const v = r4(o[k], lo, hi); if (v !== null) out[k] = v; } return out; };
const SCOPES = ["this instrument", "all stocks pooled", "this instrument, read the same way", "all stocks, read the same way"];
const ONSPEC = { n: [1, 1e6], big: [0, 1], chance: [0, 1], move_med: [0, 100], move_p80: [0, 100], beat_priced: [0, 1], vs_priced: [0, 50], d_iv: [-1, 1], d_rr: [-1, 1], follow: [0, 1], p_big: [0, 1] };
function cleanOn(t) {
	if (!t || typeof t !== "object" || Array.isArray(t) || !isStr(t.symbol) || !SYMBOL.test(t.symbol)) return null;
	const o = { symbol: t.symbol, view: ["up", "down", "unclear"].includes(t.view) ? t.view : "unclear", scope: SCOPES.includes(t.scope) ? t.scope : "", ...pick(t, ONSPEC) };
	if (t.day && typeof t.day === "object" && !Array.isArray(t.day)) { const d = pick(t.day, { big_up: [0, 1], big_down: [0, 1], small: [0, 1], up: [0, 1], up_base: [0, 1] }); if (Object.keys(d).length) o.day = d; }
	if (t.next5 && typeof t.next5 === "object" && !Array.isArray(t.next5)) {
		const n5 = pick(t.next5, { n: [1, 1e6], up: [0, 1], up_base: [0, 1], med: [-100, 100], p20: [-100, 100], p80: [-100, 100] });
		if ("n" in n5 && "up" in n5) o.next5 = n5;
	}
	if (t.flows && typeof t.flows === "object" && ["long build-up", "short covering", "short build-up", "long unwinding"].includes(t.flows.most)) {
		const sh = r4(t.flows.share, 0, 1); if (sh !== null) o.flows = { most: t.flows.most, share: sh };
	}
	if (t.spill && typeof t.spill === "object" && !Array.isArray(t.spill)) {
		const sp = {}; for (const [k, v] of Object.entries(t.spill).slice(0, 3)) { const x = r4(v, 0, 1); if (SYMBOL.test(k) && x !== null) sp[k] = x; }
		if (Object.keys(sp).length) o.spill = sp;
	}
	if (t.clean && typeof t.clean === "object") { const c = pick(t.clean, { n: [1, 1e6], big: [0, 1] }); if ("n" in c && "big" in c) o.clean = { ...c, notable: t.clean.notable === true }; }
	if (typeof t.notable === "boolean") o.notable = t.notable;
	if (typeof t.scheduled === "boolean") o.scheduled = t.scheduled;
	const d = t.direction;
	if (d && typeof d === "object" && ["edge", "early"].includes(d.level) && ["clean", "after_5d"].includes(d.test)) {
		const dd = pick(d, { hit: [0, 1], n: [1, 1e6], p: [0, 1] });
		if ("hit" in dd && "n" in dd) o.direction = { level: d.level, test: d.test, what: str(d.what, 60), lean: str(d.lean, 60), ...dd };
	}
	return o;
}
function cleanLike(x) {
	if (!x || typeof x !== "object" || !isStr(x.d) || !/^\d{4}-\d{2}-\d{2}$/.test(x.d)) return null;
	const t = str(x.t, 160);
	if (!t || !isStr(x.s) || !SYMBOL.test(x.s)) return null;
	return { d: x.d, t, s: x.s, ...pick(x, { mv: [-100, 100], z: [-50, 50], pr: [0, 50], iv: [-1, 1], f5: [-1, 1], sim: [0, 1] }) };
}
export function cleanCard(c) {
	if (!c || typeof c !== "object" || Array.isArray(c) || !isStr(c.id) || c.id.length > 40 || !/^[0-9a-zA-Z_-]+$/.test(c.id) || !isStr(c.ts) || !ISO.test(c.ts)) return null;
	const title = str(c.title, 220), l = c.label;
	if (!title || !l || typeof l !== "object" || !isStr(l.kind) || !KIND.test(l.kind) || !LEVEL.includes(l.importance)) return null;
	const on = (Array.isArray(c.on) ? c.on : []).slice(0, 3).map(cleanOn).filter(Boolean);
	if (!on.length) return null;
	return { id: c.id, ts: c.ts, title, link: isStr(c.link) && LINK.test(c.link) ? c.link : "", source: str(c.source, 40),
		label: { kind: l.kind, importance: l.importance, scheduled: l.scheduled === true, surprise: ["positive", "negative", "mixed", "none", "unknown"].includes(l.surprise) ? l.surprise : "none",
			conf: r4(l.conf, 0, 1), sure: l.sure === true, very_sure: l.very_sure === true },
		on, like: (Array.isArray(c.like) ? c.like : []).slice(0, 3).map(cleanLike).filter(Boolean),
		...(Number.isInteger(c.outlets) && c.outlets > 1 && c.outlets <= 99 ? { outlets: c.outlets } : {}) };
}
export function cleanIntel(b) {
	if (!b || typeof b !== "object" || Array.isArray(b) || b.v !== 1 || !isStr(b.asof) || !ISO.test(b.asof) || !Array.isArray(b.cards)) return null;
	const cards = b.cards.map(cleanCard).filter(Boolean).sort((x, y) => (x.ts < y.ts ? 1 : x.ts > y.ts ? -1 : 0)).slice(0, MAX_CARDS);
	const m = b.model && typeof b.model === "object" ? b.model : null;
	const out = { v: 1, asof: b.asof, student: ["deep", "linear"].includes(b.student) ? b.student : "", big_z: r4(b.big_z, 0, 10), chance: r4(b.chance, 0, 1),
		model: m ? { used: m.used === true, test: pick(m.test && typeof m.test === "object" ? m.test : {}, { n: [0, 1e7], auc: [0, 1], skill: [-1, 1] }) } : null, cards,
		...(b.audit && typeof b.audit === "object" && !Array.isArray(b.audit) ? { audit: {
			...pick(b.audit, { very_sure_share: [0, 1], very_sure_agree: [0, 1], top_share: [0, 1], top_agree: [0, 1], n: [0, 1e7] }),
			bands: (Array.isArray(b.audit.bands) ? b.audit.bands : []).slice(0, 6).filter((x) => x && isStr(x.band) && /^[0-9.]+-[0-9.]+$/.test(x.band))
				.map((x) => ({ band: x.band, ...pick(x, { n: [0, 1e7], stated: [0, 1], actual: [0, 1] }) })) } } : {}) };
	while (out.cards.length && JSON.stringify(out).length > MAX_INTEL_CHARS) out.cards.pop();
	out.n = out.cards.length;
	return out;
}

const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

// One digest in the Durable Object's storage. Requests run one at a time (the same chain as the paper book).
export class NewsBook {
	constructor(state) { this.state = state; this.chain = Promise.resolve(); }

	serial(fn) { const run = this.chain.then(fn, fn); this.chain = run.then(() => {}, () => {}); return run; }

	handle(request, url, now) { return this.serial(() => this.handle1(request, url, now)); }

	async handle1(request, url, now) {
		try {
			if (url.pathname === "/news/ingest" && request.method === "POST") {
				const d = cleanDigest(await request.json());
				if (!d) return json(400, { error: "not a valid digest" });
				await this.state.storage.put("news", { digest: d, stored_at: now });
				return json(200, { ok: true, n: d.n });
			}
			if (url.pathname === "/news/intel/ingest" && request.method === "POST") {
				const d = cleanIntel(await request.json());
				if (!d) return json(400, { error: "not valid news cards" });
				await this.state.storage.put("intel", { intel: d, stored_at: now });
				return json(200, { ok: true, n: d.n });
			}
			if (url.pathname === "/news/intel" && request.method === "GET") {
				const held = await this.state.storage.get("intel");
				const d = held && typeof held === "object" ? cleanIntel(held.intel) : null;
				return json(200, { intel: d, stored_at: d && Number.isFinite(held.stored_at) ? held.stored_at : null, now });
			}
			if (url.pathname === "/news" && request.method === "GET") {
				const held = await this.state.storage.get("news");
				const d = held && typeof held === "object" ? cleanDigest(held.digest) : null;
				return json(200, { digest: d, stored_at: d && Number.isFinite(held.stored_at) ? held.stored_at : null, now });
			}
		} catch (e) {
			return json(503, { error: "the news store is unavailable; nothing was changed" });
		}
		return json(404, { error: "no such news path" });
	}
}
