/* MarketLens alerts: the rules, evaluated the same way in the browser (live-ui.js, while the app is open) and in the
   desk's Worker every ten minutes (deploy/cloudflare/alerts.js, which pushes them to the owner's phone through ntfy).
   Pure functions over the relay's snapshot and the close-of-day baseline (overview.json: live_base and limits); every
   reading goes through LiveCore, so an alert says exactly what the app's live panels say.

   Each alert has a key that names the rule, the instrument, the side and the IST day: an alert fires once a day per key
   (the Worker keeps the keys it sent in the relay's storage; the browser in its own). Nothing here predicts a move: an
   alert says a reading crossed a line the owner set. */
(function (root) {
  "use strict";
  const LC = () => root.LiveCore || (typeof require === "function" ? require("./livecore.js") : null);

  const DEFAULT_RULES = [
    { id: "iv_extreme", on: true, label: "Front-expiry IV at a one-year extreme", hi: 0.95, lo: 0.05, scope: "indices" },
    { id: "big_move", on: true, label: "Moving more than options priced for the day", mult: 2, scope: "all" },
    { id: "gamma_flip", on: true, label: "Index crosses the hedgers' gamma flip" },
    { id: "curve_inverted", on: true, label: "An index's front expiry dearer than 30 days by", pts: 0.02 },
    { id: "ban", on: true, label: "A watchlist stock in, or near, the F&O ban", near: 0.9 },
    { id: "mcx_move", on: true, label: "An MCX commodity moving more than its options priced", mult: 2 },
    { id: "data_stale", on: true, label: "A data source behind: a warehouse table, or the site not rebuilt", behind: 2 },
    { id: "pos_walls", on: true, label: "Options positioning shifts: a wall or max pain moves, or puts overtake calls", scope: "indices" },
    { id: "pos_buildup", on: true, label: "The futures read changes (long build-up, short build-up, covering, unwinding)", scope: "indices" },
  ];
  const MCX = ["CRUDEOIL", "NATURALGAS", "GOLD", "SILVER", "COPPER", "CRUDEOILM", "NATGASMINI", "GOLDM", "SILVERM"];
  const MAX_AGE = 120, OPT_MAX_AGE = 480;

  // a rules list as the owner saved it, on top of the defaults: unknown rules dropped, numbers kept in range
  function mergeRules(saved) {
    const by = {};
    (Array.isArray(saved) ? saved : []).forEach((r) => { if (r && typeof r.id === "string") by[r.id] = r; });
    const clamp = (x, lo, hi, d) => (typeof x === "number" && Number.isFinite(x) ? Math.min(hi, Math.max(lo, x)) : d);
    return DEFAULT_RULES.map((d) => {
      const s = by[d.id] || {};
      const r = { ...d, on: typeof s.on === "boolean" ? s.on : d.on };
      if ("hi" in d) r.hi = clamp(s.hi, 0.5, 1, d.hi);
      if ("lo" in d) r.lo = clamp(s.lo, 0, 0.5, d.lo);
      if ("mult" in d) r.mult = clamp(s.mult, 1, 10, d.mult);
      if ("pts" in d) r.pts = clamp(s.pts, 0.0, 0.2, d.pts);
      if ("near" in d) r.near = clamp(s.near, 0.5, 1, d.near);
      if ("behind" in d) r.behind = Math.round(clamp(s.behind, 1, 10, d.behind));
      if ("scope" in d && ["indices", "all"].includes(s.scope)) r.scope = s.scope;
      return r;
    });
  }

  const pct = (x, d = 1) => (x * 100).toFixed(d) + "%";
  const ord = (p) => { const n = Math.round(p * 100); const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : { 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th"; return n + s; };

  // the alerts due now. quotes: the snapshot's; ov: overview.json; nowMs: the clock; opts.nse / opts.mcx / opts.eod: which
  // families to evaluate (the Worker opens each in its own hours)
  function evaluate(quotes, ov, rules, nowMs, opts = {}) {
    const L = LC();
    const R = {};
    mergeRules(rules).forEach((r) => { R[r.id] = r; });
    const day = L.istDate(nowMs), out = [];
    const add = (rule, sym, side, title, body, sev = "INFO") => out.push({ key: `${day}:${rule}:${sym}:${side}`, rule, symbol: sym, title, body, sev });
    const base = (ov && ov.live_base) || {};
    const kinds = {};
    ((ov && ov.universe) || []).forEach((u) => { kinds[u.symbol] = u.kind; });
    if (opts.nse !== false) {
      for (const sym of Object.keys(base)) {
        const b = base[sym], kind = kinds[sym] || b.kind;
        const isIdx = kind === "index";
        const r = L.readUnderlying(quotes, sym, { nowMs, maxAge: MAX_AGE, optMaxAge: OPT_MAX_AGE });
        if (r.spot === null) continue;
        const front = L.frontExpiry(r, nowMs);                       // the front as the close-of-day history defines it
        if (R.iv_extreme.on && front && (isIdx || R.iv_extreme.scope === "all")) {
          const p = L.pctVsHistory(L.tradingIV(front.atm_iv, nowMs, front.expiry), b.iv_front);   // the history is on the trading clock
          if (p !== null && p >= R.iv_extreme.hi) add("iv_extreme", sym, "hi", `${sym} options at a one-year high`, `${sym} front-expiry IV ${pct(front.atm_iv)}: ${ord(p)} percentile of the past year (${front.expiry}).`);
          if (p !== null && p <= R.iv_extreme.lo) add("iv_extreme", sym, "lo", `${sym} options at a one-year low`, `${sym} front-expiry IV ${pct(front.atm_iv)}: ${ord(p)} percentile of the past year (${front.expiry}).`);
        }
        if (R.big_move.on && front && r.spotChg !== null && (isIdx || R.big_move.scope === "all")) {
          const day1 = L.sessionMove(L.tradingIV(front.atm_iv, nowMs, front.expiry));               // one session on the trading clock
          if (Math.abs(r.spotChg) >= R.big_move.mult * day1) add("big_move", sym, r.spotChg > 0 ? "up" : "down", `${sym} ${r.spotChg > 0 ? "+" : ""}${pct(r.spotChg, 2)} today`,
            `${sym} has moved ${(Math.abs(r.spotChg) / day1).toFixed(1)}x the one-day move its options price (${pct(day1, 2)} at ${pct(front.atm_iv)} IV).`, "P2");
        }
        if (R.gamma_flip.on && isIdx && b.gamma && Number.isFinite(b.gamma.flip) && Number.isFinite(b.close)) {
          const was = b.close >= b.gamma.flip, now = r.spot >= b.gamma.flip;
          if (was !== now) add("gamma_flip", sym, now ? "above" : "below", `${sym} crossed its gamma flip`,
            `${sym} at ${Math.round(r.spot)} is ${now ? "above" : "below"} the hedgers' gamma flip (${Math.round(b.gamma.flip)}; it closed ${was ? "above" : "below"} yesterday): their hedging now ${now ? "damps" : "adds to"} moves.`, "P2");
        }
        if (R.curve_inverted.on && isIdx && front && front.days >= 2) {
          const cm = L.constantMaturity(r.expiries);
          if (cm.iv !== null && front.atm_iv - cm.iv >= R.curve_inverted.pts) add("curve_inverted", sym, "inv", `${sym} curve inverted`,
            `${sym} front expiry (${front.expiry}) at ${pct(front.atm_iv)} against ${pct(cm.iv)} for 30 days: the market is pricing something soon.`);
        }
      }
    }
    if (opts.eod && R.ban.on && ov && ov.limits && ov.limits.available) {
      const watch = new Set(((ov && ov.universe) || []).filter((u) => u.kind === "stock").map((u) => u.symbol));
      for (const s of ov.limits.ban || []) if (watch.has(s)) add("ban", s, ov.limits.ban_date || "ban", `${s} in the F&O ban`, `${s} is on NSE's F&O ban list for ${ov.limits.ban_date}: no fresh positions, only closing.`, "P2");
      for (const n of ov.limits.near || []) if (!n.in_ban && n.util >= R.ban.near) add("ban", n.symbol, "near", `${n.symbol} near the F&O ban`, `${n.symbol} open interest at ${pct(n.util, 0)} of its market-wide limit (ban at 95%).`);
    }
    // a data source that broke: in the evening window, once the day's build should have landed
    if (opts.eod && R.data_stale.on && ov) {
      const hhmm = new Date(nowMs + 5.5 * 3600e3).toISOString().slice(11, 16);
      if (ov.asof && ov.asof < day && hhmm >= "22:00") add("data_stale", "site", ov.asof, "MarketLens not rebuilt today",
        `The published site still shows data as of ${ov.asof}: the warehouse or the MarketLens build did not finish today. Check the Data warehouse and MarketLens runs.`, "P2");
      for (const t of ((ov.health && ov.health.tables) || [])) {
        if (Number.isFinite(t.behind) && t.behind >= R.data_stale.behind) add("data_stale", t.table, String(t.last), `${t.table} is ${t.behind} sessions behind`,
          `The warehouse table ${t.table} last has ${t.last}, ${t.behind} sessions behind the site's as-of day (${ov.asof}): its source may have changed or stopped answering. Data health shows the rest.`, "P2");
      }
    }
    // positioning shifts through the day: the same events the app lists under its charts (LiveCore.posEvents on the
    // relay's rows, opts.pos = {symbol: rows}), each sent once (its key holds the minute it happened and where it went)
    if (opts.pos && (R.pos_walls.on || R.pos_buildup.on)) {
      const recent = Math.floor(nowMs / 60000) - 30;                  // the cron runs every ten minutes: a change is pushed at most once, while it is fresh
      for (const sym of Object.keys(opts.pos)) {
        const kind = kinds[sym] || (base[sym] && base[sym].kind), isIdx = kind === "index" || MCX.includes(sym);
        const b = base[sym] && base[sym].fut, fb = b && b.fut_expiry > day && b.fut > 0 && b.near_oi > 0 ? { fut: b.fut, oi: b.near_oi } : null;
        for (const e of L.posEvents(opts.pos[sym] || [], fb)) {
          if (e.t < recent) continue;
          const hm = new Date(e.t * 60000 + 5.5 * 3600e3).toISOString().slice(11, 16);
          const rule = e.kind === "buildup" ? "pos_buildup" : "pos_walls";
          if (!R[rule].on || !(isIdx || R[rule].scope === "all")) continue;
          add(rule, sym, `${e.kind}:${e.t}:${e.to}`, `${sym}: ${e.text.charAt(0).toLowerCase() + e.text.slice(1)}`, `${sym} at ${hm} IST: ${e.text}. Held three minutes; the day's positioning is on the instrument's Options and Futures tabs.`);
        }
      }
    }
    if (opts.mcx && R.mcx_move.on) {
      for (const c of MCX) {
        const fq = quotes[c + "-MCX"];
        if (!fq || !(fq.age_s <= MAX_AGE) || !Number.isFinite(fq.chg)) continue;
        const r = L.readUnderlying(quotes, c, { nowMs, maxAge: MAX_AGE, optMaxAge: OPT_MAX_AGE, futName: c + "-MCX", closeHHMM: L.mcxCloseHHMM ? L.mcxCloseHHMM(nowMs) : "23:30" });
        const front = r.expiries.find((e) => e.ok);
        if (!front) continue;
        const chg = fq.chg / 100, day1 = front.atm_iv / Math.sqrt(252);
        if (Math.abs(chg) >= R.mcx_move.mult * day1) add("mcx_move", c, chg > 0 ? "up" : "down", `${c} ${chg > 0 ? "+" : ""}${pct(chg, 2)} today`,
          `${c} has moved ${(Math.abs(chg) / day1).toFixed(1)}x the one-day move its options price (${pct(day1, 2)} at ${pct(front.atm_iv)} IV).`, "P2");
      }
    }
    return out;
  }

  const api = { DEFAULT_RULES, mergeRules, evaluate };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.AlertRules = api;
})(typeof window !== "undefined" ? window : globalThis);
