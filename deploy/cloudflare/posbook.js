// MarketLens positioning through the day: once a minute, for every underlying the board carries live, one row of how it is
// positioned (LiveCore.positioning: the front expiry's call and put open interest, its walls and max pain, the near future's
// price and open interest, and the open interest over every live expiry), kept for today and served at /live/positioning
// with the read key. The app draws the day from it: when the walls moved, when puts overtook calls, when the futures read
// changed (LiveCore.posEvents).
//
// DISPLAY ONLY, like the rest of the live view: nothing here is read by the paper desk or any trading code, and it is not a
// record (the recorder's Parquet is). Rows are taken from the board as it stands at that minute, so a quiet feed shows as a
// gap, never as invented rows. A stock's chain can be some minutes old (the poller rotates the chains): each row says how old.
//
// Bounded: at most MAX_SYMS underlyings (indices and MCX first, then by open interest when first seen in the day), at most
// MAX_ROWS rows each (an MCX day is 870 minutes), today only. One storage key per underlying, written at most every five
// minutes and only when it changed, read back and re-checked when the object starts.

import "./livecore.js";

export const MAX_SYMS = 80;
export const MAX_ROWS = 900;
export const FLUSH_MS = 5 * 60000;
const PRIORITY = ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "SENSEX", "BANKEX",
	"CRUDEOIL", "NATURALGAS", "GOLD", "SILVER", "COPPER", "GOLDM", "SILVERM", "CRUDEOILM", "NATGASMINI", "ZINC", "ALUMINIUM", "LEAD"];
const NAME = /^[A-Z0-9&-]{1,24}$/;
const LC = () => globalThis.LiveCore;
const N = LC().POS_COLS.length;

// the underlyings with options on the board, each with only its own names (one pass over the board, not one per underlying)
export function underlyings(quotes) {
	const OPT = LC().OPT, by = new Map();
	for (const name in quotes) {
		const m = OPT.exec(name);
		if (!m) continue;
		const u = m[1];
		if (!by.has(u)) by.set(u, {});
		by.get(u)[name] = quotes[name];
	}
	for (const [u, sub] of by) for (const extra of [u, u + "-FUT", u + "-MCX"]) if (quotes[extra]) sub[extra] = quotes[extra];
	return by;
}

function goodRow(a) {
	return Array.isArray(a) && a.length === N && Number.isInteger(a[0]) && a.every((v) => v === null || (typeof v === "number" && Number.isFinite(v)));
}

export class PosBook {
	constructor() {
		this.m = new Map();            // underlying -> { day, expiry, rows: [[...POS_COLS], ...] }
		this.dirty = new Set();
		this.lastMinute = null;
		this.lastFlush = 0;
	}

	// One row a minute per underlying, from the board's snapshot quotes ({name: {ltp, oi, age_s, ...}}). Returns how many rows were taken.
	record(quotes, nowMs) {
		const minute = Math.floor(nowMs / 60000);
		if (minute === this.lastMinute) return 0;
		this.lastMinute = minute;
		const L = LC(), day = L.istDate(nowMs);
		const groups = underlyings(quotes || {});
		const reads = [];
		for (const [u, sub] of groups) {
			if (!NAME.test(u)) continue;
			const mcx = !!sub[u + "-MCX"];
			const r = L.positioning(sub, u, nowMs, mcx ? { futName: u + "-MCX" } : {});
			if (r) reads.push([u, r]);
		}
		// which underlyings to keep: those already kept today, then the priority list, then by open interest
		const rank = (u, r) => { const i = PRIORITY.indexOf(u); return i >= 0 ? -1e18 + i : -((r.c_all || 0) + (r.p_all || 0)); };
		reads.sort((a, b) => rank(a[0], a[1]) - rank(b[0], b[1]));
		let n = 0;
		for (const [u, r] of reads) {
			let e = this.m.get(u);
			if (e && e.day !== day) { e.rows = []; e.day = day; }
			if (!e) {
				if (this.m.size >= MAX_SYMS) { this.evictStale(day); if (this.m.size >= MAX_SYMS) continue; }
				e = { day, expiry: null, rows: [] };
				this.m.set(u, e);
			}
			const last = e.rows[e.rows.length - 1];
			if (last && last[0] >= minute) continue;
			e.rows.push(L.posRow(r));
			if (r.expiry) e.expiry = r.expiry;
			if (e.rows.length > MAX_ROWS) e.rows.splice(0, e.rows.length - MAX_ROWS);
			this.dirty.add(u);
			n += 1;
		}
		return n;
	}

	evictStale(day) {
		for (const [u, e] of this.m) if (e.day !== day) { this.m.delete(u); this.dirty.add(u); }
	}

	view(u, nowMs) {
		const e = this.m.get(u), day = LC().istDate(nowMs);
		const rows = e && e.day === day ? e.rows : [];
		return { name: u, day, expiry: e && e.day === day ? e.expiry : null, cols: LC().POS_COLS, rows };
	}

	async load(storage) {
		const idx = await storage.get("pos:index");
		if (!Array.isArray(idx)) return;
		const keys = idx.filter((u) => typeof u === "string" && NAME.test(u)).slice(0, MAX_SYMS).map((u) => `pos:${u}`);
		if (!keys.length) return;
		const got = await storage.get(keys);
		for (const [k, v] of got instanceof Map ? got : Object.entries(got || {})) {
			const u = k.slice(4);
			if (!v || typeof v !== "object" || typeof v.day !== "string" || !Array.isArray(v.rows) || this.m.has(u)) continue;
			const rows = v.rows.filter(goodRow).slice(-MAX_ROWS);
			for (let i = 1; i < rows.length; i++) if (rows[i][0] <= rows[i - 1][0]) { rows.length = i; break; }        // minutes must rise
			this.m.set(u, { day: v.day, expiry: typeof v.expiry === "string" ? v.expiry : null, rows });
		}
	}

	async maybeFlush(storage, nowMs) {
		if (nowMs - this.lastFlush < FLUSH_MS || !this.dirty.size) return 0;
		this.lastFlush = nowMs;
		const todo = [...this.dirty];
		this.dirty.clear();
		let done = 0;
		for (const u of todo) {
			try {
				const e = this.m.get(u);
				if (e) await storage.put(`pos:${u}`, e); else await storage.delete(`pos:${u}`);
				done += 1;
			} catch (err) { this.dirty.add(u); }
		}
		try { await storage.put("pos:index", [...this.m.keys()]); } catch (err) { /* the next flush writes it */ }
		return done;
	}

	async handle(request, url, nowMs) {
		if (request.method !== "GET") return new Response(JSON.stringify({ error: "GET only" }), { status: 405, headers: { "content-type": "application/json" } });
		const name = (url.searchParams.get("name") || "").toUpperCase(), many = url.searchParams.get("names");
		let body;
		if (many !== null) {                                                  // several at once, for the alert cron: one request, not one per name
			const want = many.toUpperCase().split(",").filter((u) => NAME.test(u)).slice(0, MAX_SYMS);
			body = { by: Object.fromEntries(want.map((u) => [u, this.view(u, nowMs).rows])) };
		} else body = name ? (NAME.test(name) ? this.view(name, nowMs) : { error: "not an instrument name" }) : { names: [...this.m.keys()].sort() };
		return new Response(JSON.stringify(body), { status: body.error ? 400 : 200, headers: { "content-type": "application/json", "cache-control": "no-store" } });
	}
}
