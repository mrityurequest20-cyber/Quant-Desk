// MCX price history for MarketLens (quantdesk/data/fyers_history.py): daily candles of each commodity's continuous future,
// licensed Fyers data, so it lives here, in the private relay, and is read only with the owner's key.
//
//   POST /live/mcxhist/ingest  the Fyers job (INGEST key): {name, rows: [[YYYY-MM-DD, o, h, l, c, v, oi|null], ...]}; an empty
//                              rows list only asks which years are held
//   GET  /live/mcxhist          the app (READ key): {names: {NAME: {first, last, n}}}
//   GET  /live/mcxhist?name=X   the app (READ key): {name, rows, years}
//
// Stored by commodity and year ("mh:NAME:YYYY": {day: row}) so no value nears the Durable Object's 128 KiB cap. Every row is
// re-checked (a date, five positive finite numbers, high >= low); the newest write for a day wins.

export const NAMES = /^[A-Z][A-Z0-9]{1,14}$/;
export const MAX_ROWS = 400;
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const fin = (x) => typeof x === "number" && Number.isFinite(x);

export function cleanRows(rows) {
	const out = [];
	for (const r of Array.isArray(rows) ? rows.slice(0, MAX_ROWS) : []) {
		if (!Array.isArray(r) || r.length < 6 || typeof r[0] !== "string" || !DAY.test(r[0])) continue;
		const [o, h, l, c, v] = r.slice(1, 6);
		if (![o, h, l, c, v].every(fin) || Math.min(o, h, l, c) <= 0 || v < 0 || h < l) continue;
		out.push([r[0], o, h, l, c, v, fin(r[6]) ? r[6] : null]);
	}
	return out;
}

const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

export class McxHistBook {
	constructor(state) { this.state = state; this.chain = Promise.resolve(); }

	serial(fn) { const run = this.chain.then(fn, fn); this.chain = run.then(() => {}, () => {}); return run; }

	handle(request, url, now) { return this.serial(() => this.handle1(request, url, now)); }

	async index() { return (await this.state.storage.get("mh:index")) || {}; }

	async handle1(request, url, now) {
		try {
			if (url.pathname === "/mcxhist/ingest" && request.method === "POST") {
				const b = await request.json();
				const name = b && typeof b.name === "string" ? b.name.trim().toUpperCase() : "";
				if (!NAMES.test(name)) return json(400, { error: "not a commodity name" });
				const rows = cleanRows(b.rows);
				const idx = await this.index();
				const entry = idx[name] || { years: [] };
				const byYear = {};
				for (const r of rows) (byYear[r[0].slice(0, 4)] ||= []).push(r);
				for (const [y, rs] of Object.entries(byYear)) {
					const key = `mh:${name}:${y}`;
					const held = (await this.state.storage.get(key)) || {};
					for (const r of rs) held[r[0]] = r;
					await this.state.storage.put(key, held);
					if (!entry.years.includes(+y)) entry.years.push(+y);
				}
				if (rows.length) {
					entry.years.sort((a, b) => a - b);
					entry.stored_at = now;
					idx[name] = entry;
					await this.state.storage.put("mh:index", idx);
				}
				return json(200, { ok: true, name, n: rows.length, years: entry.years });
			}
			if (url.pathname === "/mcxhist" && request.method === "GET") {
				const idx = await this.index();
				const name = (url.searchParams.get("name") || "").trim().toUpperCase();
				if (!name) {
					const names = {};
					for (const [n, e] of Object.entries(idx)) names[n] = { years: e.years, stored_at: e.stored_at || null };
					return json(200, { names });
				}
				if (!NAMES.test(name)) return json(400, { error: "not a commodity name" });
				const e = idx[name];
				if (!e) return json(200, { name, rows: [], years: [] });
				const rows = [];
				for (const y of e.years) Object.values((await this.state.storage.get(`mh:${name}:${y}`)) || {}).forEach((r) => rows.push(r));
				rows.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
				return json(200, { name, rows, years: e.years, stored_at: e.stored_at || null });
			}
		} catch (e) {
			return json(503, { error: "the history store is unavailable; nothing was changed" });
		}
		return json(404, { error: "no such history path" });
	}
}
