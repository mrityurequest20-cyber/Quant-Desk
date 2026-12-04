// MarketLens alerts, the Worker's side: on each ten-minute cron firing in market hours, read the live relay's snapshot and
// MarketLens's close-of-day baseline (overview.json, from the published site), evaluate the owner's rules with the app's
// own code (livecore.js and alertrules.js, byte-for-byte copies of marketlens/web/: a test compares them), keep the ones
// not sent today (the relay's alert store) and push each to the owner's phone through ntfy, as the watchdog does.
//
// Read-only and display-only, like the rest of MarketLens: it places nothing, holds no position, and its only secret is the
// ntfy topic the watchdog already uses. It never throws into the cron: the desk's alarm clock runs before it and is never
// held up by it (worker.js).
//
// Hours (IST): NSE rules on trading days 09:20-15:30; MCX rules on weekdays 09:05 to MCX's close (23:30, or 23:55 while the US is
// off daylight saving: livecore.js mcxCloseHHMM); the end-of-day ban list once the
// site is rebuilt in the evening, 20:30-23:50 on trading days.

import "./livecore.js";
import "./alertrules.js";
import { ist, isTradingDate, pushNtfy } from "./watchdog.js";
import { LENS_ORIGIN } from "./lens.js";

const FETCH_MS = 8000;
let cached = { at: 0, ov: null };

export function windows(nowMs) {
	const t = ist(nowMs), trading = isTradingDate(t.date), weekday = t.dow >= 1 && t.dow <= 5;
	return { nse: trading && t.hhmm >= "09:20" && t.hhmm <= "15:30", mcx: weekday && t.hhmm >= "09:05" && t.hhmm <= globalThis.LiveCore.mcxCloseHHMM(nowMs),
		eod: trading && t.hhmm >= "20:30" && t.hhmm <= "23:50", day: t.date, hhmm: t.hhmm };
}

async function overview(env, nowMs, fetchFn) {
	if (cached.ov && nowMs - cached.at < 20 * 60000) return cached.ov;
	const origin = String(env.LENS_ORIGIN || LENS_ORIGIN).replace(/\/+$/, "");
	const [r, b] = await Promise.all([fetchFn(`${origin}/data/overview.json`, { signal: AbortSignal.timeout(FETCH_MS) }),
		fetchFn(`${origin}/data/live_base.json`, { signal: AbortSignal.timeout(FETCH_MS) })]);
	if (!r.ok) throw new Error(`overview.json answered ${r.status}`);
	const ov = await r.json();
	// the live baseline has its own file (the site keeps the overview small); an older site still carries it inside
	ov.live_base = b.ok ? await b.json() : ov.live_base || {};
	cached = { at: nowMs, ov };
	return cached.ov;
}

export async function runAlerts(event, env, deps = {}, log = console.log) {
	const nowMs = event.scheduledTime ?? Date.now();
	const w = windows(nowMs);
	if (!(w.nse || w.mcx || w.eod)) return { ran: false, why: "outside market hours" };
	if (!env.LIVE) return { ran: false, why: "no live relay" };
	// Alerts are evaluated and recorded (the app's Alerts page and its browser notifications read the record) whether or not a phone
	// topic is set; only the ntfy push needs NTFY_TOPIC. Until 4 Dec 2026 a missing topic silently skipped everything: the RBI-day
	// big moves of AXISBANK (10:16 IST) and KOTAKBANK (10:20) were never recorded.
	const push = !!String(env.NTFY_TOPIC || "").trim();
	const fetchFn = deps.fetch || fetch;
	const stub = env.LIVE.get(env.LIVE.idFromName("board"));
	const [ov, snap, state] = await Promise.all([
		overview(env, nowMs, fetchFn),
		stub.fetch("https://live/snapshot").then((r) => r.json()),
		stub.fetch("https://live/alerts/state").then((r) => (r.ok ? r.json() : { rules: [] })),
	]);
	// the day's positioning rows of the names the positioning rules watch (indices and MCX; every name when a rule is set to all)
	let pos = null;
	try {
		const R = Object.fromEntries(globalThis.AlertRules.mergeRules(state.rules).map((r) => [r.id, r]));
		if ((w.nse || w.mcx) && (R.pos_walls.on || R.pos_buildup.on)) {
			const all = R.pos_walls.scope === "all" || R.pos_buildup.scope === "all";
			const idx = ((ov && ov.universe) || []).filter((u) => all || u.kind === "index").map((u) => u.symbol);
			const names = [...new Set([...(w.nse ? idx : []), ...(w.mcx ? ["CRUDEOIL", "NATURALGAS", "GOLD", "SILVER", "COPPER"] : [])])];
			if (names.length) {
				const r = await stub.fetch("https://live/positioning?names=" + encodeURIComponent(names.join(",")));
				if (r.ok) pos = (await r.json()).by || null;
			}
		}
	} catch (e) { pos = null; /* the other rules still run */ }
	const alerts = globalThis.AlertRules.evaluate((snap && snap.quotes) || {}, ov, state.rules, nowMs, { nse: w.nse, mcx: w.mcx, eod: w.eod, pos });
	if (!alerts.length) return { ran: true, n: 0, sent: 0 };
	const res = await stub.fetch("https://live/alerts/sent", { method: "POST", body: JSON.stringify({ alerts }) });
	const fresh = new Set(res.ok ? (await res.json()).fresh || [] : []);
	let sent = 0;
	if (push) {
		for (const a of alerts.filter((x) => fresh.has(x.key)).slice(0, 8)) {      // never a flood: eight a firing at most
			const r = await pushNtfy(env, { sev: a.sev, check: "MARKET", title: a.title, body: a.body, link: "" });
			if (r.ok) sent += 1;
		}
	}
	log(`marketlens alerts ${w.day} ${w.hhmm}: ${alerts.length} due, ${fresh.size} new, ${push ? sent + " pushed" : "recorded only (no NTFY_TOPIC: no phone push)"}`);
	return { ran: true, n: alerts.length, fresh: fresh.size, sent, ...(push ? {} : { push: false }) };
}
