/* MarketLens: the Lens. The price so far, then the range its options price to each of the next expiries:
   centred on the futures price for that expiry and as wide as its at-the-money straddle (term.now in data/sym/*.json).
   Under it, the odds in dots: how often the price ended inside a range priced like this (the scorecard bucket for the next expiry's days to go,
   else scorecard.inside_all over every horizon, labelled so).
   Ruginski et al. (2016) found people read a shaded cone as "where it will go"; ten dots read as a frequency do
   better (Kay et al., CHI 2016), so the odds always sit right under the drawing. Pure functions, testable in node. */
(function (root) {
  "use strict";
  const DAY = 86400e3;
  const fin = (x) => typeof x === "number" && isFinite(x);
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const day = (s) => Date.parse(s + "T00:00:00Z");
  const dShort = (s) => { const t = new Date(day(s)); return `${WEEKDAYS[t.getUTCDay()]} ${t.getUTCDate()} ${MONTHS[t.getUTCMonth()]}`; };
  const inr = (x, d = 0) => Number(x).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d });
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  // the model: history, the priced ranges, the odds; null when there is nothing honest to draw
  function build(d, opts = {}) {
    const sessions = opts.sessions || 30, horizon = opts.horizonDays || 40, maxExp = opts.maxExpiries || 3;
    const ser = (d && d.series) || {}, dates = ser.d || [], close = ser.close || [];
    const hist = [];
    for (let i = Math.max(0, dates.length - sessions); i < dates.length; i++) if (fin(close[i])) hist.push({ d: dates[i], p: close[i] });
    if (hist.length < 5) return null;
    const asof = hist[hist.length - 1].d;
    const now = ((d.term && d.term.now) || []).filter((x) => fin(x.straddle) && fin(x.F) && x.straddle > 0 && x.F > 0 && x.expiry > asof);
    let exp = now.filter((x) => day(x.expiry) - day(asof) <= horizon * DAY).slice(0, maxExp);
    if (!exp.length && now.length) exp = now.slice(0, 1);
    if (!exp.length) return null;
    const ranges = exp.map((x) => ({ expiry: x.expiry, label: dShort(x.expiry), days: x.days, series: x.series || "",
      mid: x.F, lo: x.F - x.straddle, hi: x.F + x.straddle, move: x.straddle / x.F, straddle: x.straddle, iv: x.iv }));
    const sc = d.scorecard || {};
    // the odds for this horizon: the scorecard bucket (days to expiry) the next expiry falls in, if it has the cases;
    // otherwise the rate over every horizon, and say so (the ratio of realised to priced moves differs by horizon)
    const b = horizonBucket(sc.buckets, ranges[0].days);
    const held = b ? b.inside : fin(sc.inside_all) ? sc.inside_all : null;
    return { symbol: (d.meta && d.meta.symbol) || "", name: (d.meta && d.meta.name) || "", asof, spot: hist[hist.length - 1].p,
      hist, ranges, held, heldN: b ? b.n : sc.n || null, heldHorizon: b ? b.bucket.replace(/-/, "–") : null,
      since: (sc.since || "").slice(0, 4) };
  }
  function horizonBucket(buckets, days, minN = 100) {
    if (!Array.isArray(buckets) || !fin(days)) return null;
    for (const b of buckets) {
      const m = /^(\d+)\s*-\s*(\d+)/.exec((b && b.bucket) || "");
      if (m && days >= +m[1] && days <= +m[2] && fin(b.inside) && (b.n || 0) >= minN) return b;
    }
    return null;
  }

  // round tick values for the price axis
  function ticks(lo, hi, n = 4) {
    const span = hi - lo, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => span / s <= n + 0.5) || 10 * mag;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
    return out;
  }

  // the drawing: an inline SVG that takes its colours from the page's tokens (light and dark alike)
  function svg(m, opts = {}) {
    const W = opts.width || 1000, Hh = opts.height || 320, padL = 8, padR = opts.compact ? 64 : 120, padT = 16, padB = 34;
    // history on the left 62% of the plot, the priced future on the right: each on its own time scale, so a
    // short expiry still gets room to be read (the dates under the axis say how far each side reaches)
    const tH0 = day(m.hist[0].d), tNow = day(m.hist[m.hist.length - 1].d), tEnd = day(m.ranges[m.ranges.length - 1].expiry);
    const plotW = W - padL - padR, split = padL + plotW * 0.62;
    const lo = Math.min(...m.hist.map((h) => h.p), ...m.ranges.map((r) => r.lo));
    const hi = Math.max(...m.hist.map((h) => h.p), ...m.ranges.map((r) => r.hi));
    const pad = (hi - lo) * 0.08, y0 = lo - pad, y1 = hi + pad;
    const X = (s) => { const t = day(s); return t <= tNow ? padL + (t - tH0) / Math.max(tNow - tH0, DAY) * (split - padL) : split + (t - tNow) / Math.max(tEnd - tNow, DAY) * (W - padR - split); };
    const Y = (v) => padT + (y1 - v) / (y1 - y0) * (Hh - padT - padB);
    const f = (v) => v.toFixed(1);
    const dp = m.spot >= 1000 ? 0 : 1;
    const last = m.hist[m.hist.length - 1];
    const xNow = X(last.d);
    const grid = ticks(y0, y1).map((v) => `<line x1="${padL}" x2="${W - padR}" y1="${f(Y(v))}" y2="${f(Y(v))}" stroke="var(--grid)" stroke-width="1"/>`).join("");
    const gl = ticks(y0, y1).map((v) => `<text class="gl" x="${padL + 2}" y="${f(Y(v) - 5)}" font-size="11" fill="var(--text-3)">${inr(v, v % 1 ? 1 : 0)}</text>`).join("");
    // the priced zone: one fan from today to the furthest expiry, then a darker band at each expiry
    const far = m.ranges[m.ranges.length - 1];
    const fan = `<path d="M${f(xNow)},${f(Y(last.p))} ${m.ranges.map((r) => `L${f(X(r.expiry))},${f(Y(r.hi))}`).join(" ")} L${f(X(far.expiry))},${f(Y(far.lo))} ${m.ranges.slice().reverse().map((r) => `L${f(X(r.expiry))},${f(Y(r.lo))}`).join(" ")} Z" fill="var(--fill)" stroke="none"/>`;
    // a band's "±x%" goes only where the next band leaves room for it; the furthest band always has its label
    const xs = m.ranges.map((r) => X(r.expiry));
    const show = xs.map((x, i) => i === xs.length - 1 || xs[i + 1] - x >= 62);
    const bands = m.ranges.map((r, i) => {
      const x = X(r.expiry), lab = `±${(r.move * 100).toFixed(1)}%`;
      return `<line x1="${f(x)}" x2="${f(x)}" y1="${f(Y(r.hi))}" y2="${f(Y(r.lo))}" stroke="var(--acc)" stroke-width="2" stroke-linecap="round"/>
        <line x1="${f(x - 5)}" x2="${f(x + 5)}" y1="${f(Y(r.hi))}" y2="${f(Y(r.hi))}" stroke="var(--acc)" stroke-width="2"/>
        <line x1="${f(x - 5)}" x2="${f(x + 5)}" y1="${f(Y(r.lo))}" y2="${f(Y(r.lo))}" stroke="var(--acc)" stroke-width="2"/>
        ${show[i] ? `<text class="gl" x="${f(x + 9)}" y="${f(Y(r.hi) + 4)}" font-size="11.5" font-weight="600" fill="var(--acc)">${lab}</text>` : ""}
        ${show[i] && x - xNow >= (i === m.ranges.length - 1 ? 128 : 92) ? `<text class="gl" x="${f(x)}" y="${Hh - 12}" font-size="11" text-anchor="${i === m.ranges.length - 1 ? "end" : "middle"}" fill="var(--text-3)">${esc(r.label)}</text>` : ""}`;
    }).join("");
    const path = m.hist.map((h, i) => `${i ? "L" : "M"}${f(X(h.d))},${f(Y(h.p))}`).join(" ");
    const first = m.hist[0];
    return `<svg class="lens-svg" viewBox="0 0 ${W} ${Hh}" width="${W}" height="${Hh}" role="img" aria-label="${esc(caption(m))}">
      ${grid}${fan}
      <line x1="${f(xNow)}" x2="${f(xNow)}" y1="${padT}" y2="${Hh - padB}" stroke="var(--line)" stroke-dasharray="3 4"/>
      <path d="${path}" fill="none" stroke="var(--text)" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
      <circle cx="${f(xNow)}" cy="${f(Y(last.p))}" r="4.5" fill="var(--text)" stroke="var(--surface)" stroke-width="2.5"/>
      ${bands}
      <text class="gl" x="${f(X(first.d))}" y="${Hh - 12}" font-size="11" fill="var(--text-3)">${esc(dShort(first.d))}</text>
      <text class="gl" x="${f(xNow)}" y="${Hh - 12}" font-size="11" text-anchor="middle" fill="var(--text-2)">Today ${inr(last.p, dp)}</text>
      ${gl}</svg>`;
  }

  // the odds: ten dots, the filled ones the times in ten it held
  function oddsHtml(m) {
    if (!fin(m.held)) return "";
    const k = Math.max(0, Math.min(10, Math.round(m.held * 10)));
    const dots = Array.from({ length: 10 }, (_, i) => `<i class="${i < k ? "on" : ""}"></i>`).join("");
    const who = m.name ? m.name.replace(/ (Ltd|Limited)\.?$/i, "") : m.symbol;
    return `<div class="odds"><span class="odds-dots" aria-hidden="true">${dots}</span><span><b>Held ${k} times in 10.</b> Since ${esc(m.since || "2019")}, ${esc(who)} ended inside a range priced like this ${m.heldHorizon ? `, ${esc(m.heldHorizon)} before expiry,` : " (counting every horizon from 1 to 45 days)"} ${Math.round(m.held * 100)}% of the time. So expect it to break out about ${10 - k} times in 10.</span></div>`;
  }

  function caption(m) {
    const r = m.ranges[0], dp = m.spot >= 1000 ? 0 : 1;
    return `Options price ${m.symbol} to move about ±${(r.move * 100).toFixed(1)}% by ${r.label}: ${inr(r.lo, dp)} to ${inr(r.hi, dp)}.`;
  }

  // the answer first: one sentence, then the range in numbers
  function headline(m) {
    const r = m.ranges[0];
    return { h1: `Options price ${m.symbol} to move about ±${(r.move * 100).toFixed(1)}% by ${r.label}.`,
      lead: `That is ${inr(r.lo, m.spot >= 1000 ? 0 : 1)} to ${inr(r.hi, m.spot >= 1000 ? 0 : 1)}, a range as wide as the at-the-money straddle, centred on the futures price.` };
  }

  function tableHtml(m) {
    const dp = m.spot >= 1000 ? 0 : 1;
    return `<div class="lens-exp">${m.ranges.map((r) => `<div class="row"><span><b>${esc(r.label)}</b> <span class="muted">${esc(r.series)}</span></span><span class="num acc">±${(r.move * 100).toFixed(1)}%</span><span class="num">${inr(r.lo, dp)} – ${inr(r.hi, dp)}</span><span class="num a-only muted">straddle ${inr(r.straddle, 2)}</span></div>`).join("")}</div>`;
  }


  // the day so far against a normal day: today's move divided by the move options price for one day (IV / sqrt 252).
  // The blue band is one priced day either side; the dashed amber lines are twice that, where the "moving more than
  // priced" alert fires. rows: [{ symbol, name, chg, iv }], chg and iv as fractions.
  function dayRead(r) {
    if (!fin(r.chg) || !fin(r.iv) || r.iv <= 0) return null;
    const day = r.iv / Math.sqrt(252);
    return { day, ratio: Math.abs(r.chg) / day };
  }
  function dayBandsHtml(rows) {
    const ok = rows.map((r) => ({ r, k: dayRead(r) })).filter((x) => x.k);
    if (!ok.length) return "";
    const x = (v, d) => 50 + Math.max(-2.5, Math.min(2.5, v / d)) / 2.5 * 50;
    return `<div class="daybands">${ok.map(({ r, k }) => {
      const hot = k.ratio >= 2, sg = r.chg >= 0 ? "+" : "−";
      return `<div class="dband"><span class="dband-n"><b>${esc(r.symbol)}</b>${r.name ? `<span>${esc(r.name)}</span>` : ""}</span>
        <span class="num dband-c" style="color:${r.chg >= 0 ? "var(--pos)" : "var(--neg)"}">${sg}${Math.abs(r.chg * 100).toFixed(2)}%</span>
        <span class="dband-t" aria-hidden="true"><i class="z" style="left:${x(-k.day, k.day)}%;width:${x(k.day, k.day) - x(-k.day, k.day)}%"></i><i class="m"></i><i class="a" style="left:${x(-2 * k.day, k.day)}%"></i><i class="a" style="left:${x(2 * k.day, k.day)}%"></i><i class="p${hot ? " hot" : ""}" style="left:${x(r.chg, k.day).toFixed(1)}%"></i></span>
        <span class="num dband-r${hot ? " hot" : ""}">${k.ratio.toFixed(1)}×</span></div>`;
    }).join("")}</div>`;
  }

  const API = { build, svg, oddsHtml, headline, tableHtml, caption, ticks, dShort, dayRead, dayBandsHtml };
  if (typeof module === "object" && module.exports) module.exports = API;
  else root.MLLens = API;
})(typeof window !== "undefined" ? window : this);
