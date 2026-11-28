/* MarketLens: "Explain" on every chart. A plain-language reading written from the numbers the chart is showing right
   now: the period on screen (the time-range buttons, or a zoom), and in the session the live values. Nothing here is
   stored text: when the chart changes, the explanation is written again from its new data.

   explain(id, option, ctx) -> [lines]   pure: an ECharts option in, sentences out (tested in marketlens/tests)
   attach(el, chartInstance)             adds the "Explain" button to the chart's card and keeps the reading current */
(function (root) {
  "use strict";

  // ---------------------------------------------------------------- small helpers
  const fin = (v) => typeof v === "number" && isFinite(v);
  const yv = (d) => (Array.isArray(d) ? d[1] : d && typeof d === "object" ? (Array.isArray(d.value) ? d.value[1] : d.value) : d);
  const xv = (d) => (Array.isArray(d) ? d[0] : d && typeof d === "object" && Array.isArray(d.value) ? d.value[0] : null);
  const nameOf = (d) => (d && typeof d === "object" && !Array.isArray(d) ? d.name : Array.isArray(d) && typeof d[2] === "string" ? d[2] : null);
  const pct = (v, d = 1) => (fin(v) ? (v * 100).toFixed(d) + "%" : "—");
  const spct = (v, d = 1) => (fin(v) ? (v >= 0 ? "+" : "−") + Math.abs(v * 100).toFixed(d) + "%" : "—");
  const pts = (v, d = 1) => (fin(v) ? (v >= 0 ? "+" : "−") + Math.abs(v * 100).toFixed(d) + " pts" : "—");
  const num = (v, d = 0) => (fin(v) ? v.toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d }) : "—");
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const day = (s) => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s)); return m ? `${+m[3]} ${MON[+m[2] - 1]} ${m[1]}` : String(s); };
  const ord = (p) => { const n = Math.round(p * 100); const t = n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th"; return n + t; };
  const level = (p) => (!fin(p) ? "—" : p < 0.1 ? "very low" : p < 0.3 ? "on the low side" : p <= 0.7 ? "normal" : p <= 0.9 ? "on the high side" : "very high");

  function window_(o) {                           // the index range on screen: the zoom if any, else everything
    const n = Math.max(0, ...((o.series || []).map((s) => (s.data || []).length)));
    const z = (o.dataZoom || [])[0];
    let a = 0, b = n - 1;
    if (z && fin(z.startValue)) a = Math.max(0, z.startValue);
    if (z && fin(z.endValue)) b = Math.min(n - 1, z.endValue);
    return [a, b];
  }
  const xcat = (o) => ((o.xAxis || [])[0] && o.xAxis[0].type === "category" ? o.xAxis[0].data || [] : null);
  const ycat = (o) => ((o.yAxis || [])[0] && o.yAxis[0].type === "category" ? o.yAxis[0].data || [] : null);
  function series(o, key) {
    const s = typeof key === "number" ? (o.series || [])[key] : (o.series || []).find((x) => x.name === key);
    return s ? (s.data || []).map(yv).map((v) => (fin(+v) && v !== null && v !== "" && v !== "-" ? +v : null)) : null;
  }
  function stats(vals, a, b) {               // over the window: last value and its date index, rank, high, low, first
    let last = null, li = -1, first = null, fi = -1, hi = -Infinity, hiI = -1, lo = Infinity, loI = -1;
    const w = [];
    for (let i = a; i <= b; i++) {
      const v = vals[i];
      if (!fin(v)) continue;
      w.push(v);
      if (fi < 0) { first = v; fi = i; }
      last = v; li = i;
      if (v > hi) { hi = v; hiI = i; }
      if (v < lo) { lo = v; loI = i; }
    }
    if (li < 0) return null;
    const rank = w.length > 1 ? w.filter((v) => v < last).length / (w.length - 1) : null;
    const med = [...w].sort((x, y) => x - y)[Math.floor(w.length / 2)];
    return { last, li, first, fi, hi, hiI, lo, loI, rank, n: w.length, med, w };
  }
  const back = (vals, i, k) => { for (let j = i - k; j >= 0; j--) if (fin(vals[j])) return vals[j]; return null; };
  const period = (o) => { const xs = xcat(o); if (!xs || !xs.length) return ""; const [a, b] = window_(o); return `${day(xs[a])} to ${day(xs[b])}`; };

  // ---------------------------------------------------------------- one explainer per chart (by its element id)
  const E = {};

  E.vix = (o) => {
    const xs = xcat(o), [a, b] = window_(o), v = series(o, 0), s = stats(v, a, b);
    if (!s) return [];
    const m20 = back(v, s.li, 20);
    return [
      `India VIX is ${s.last.toFixed(1)} on ${day(xs[s.li])}: ${level(s.rank)} for the period shown (${ord(s.rank)} percentile)` +
        ((() => { const y = stats(v, Math.max(0, s.li - 252), s.li); return y && y.n > 200 && b - a > 300 ? `, and ${level(y.rank)} for the past year (${ord(y.rank)} percentile).` : "."; })()),
      `Divide by 16 for the daily move options expect: NIFTY is priced to move about ${(s.last / 16).toFixed(2)}% a day.`,
      `Highest in this period: ${s.hi.toFixed(1)} on ${day(xs[s.hiI])}. Lowest: ${s.lo.toFixed(1)} on ${day(xs[s.loI])}.`,
      fin(m20) ? `Over the last 20 sessions it has ${s.last > m20 ? "risen" : "fallen"} from ${m20.toFixed(1)} to ${s.last.toFixed(1)}: fear is ${s.last > m20 ? "building" : "easing"}.` : "",
      "Higher means more fear priced into options. Spikes have historically come down faster than calm stretches ended.",
    ];
  };

  E.ivrv = (o) => {
    const xs = xcat(o), [a, b] = window_(o), iv = series(o, "Implied 30d"), rv = series(o, "Realised 21d");
    const si = stats(iv, a, b), sr = stats(rv, a, b);
    if (!si || !sr) return [];
    let dear = 0, both = 0;
    for (let i = a; i <= b; i++) if (fin(iv[i]) && fin(rv[i])) { both++; if (iv[i] > rv[i]) dear++; }
    const gap = si.last - sr.last;
    return [
      `Options charge ${pct(si.last)} a year (implied volatility) against ${pct(sr.last)} of actual movement over the last 21 sessions (realised).`,
      gap >= 0 ? `Options are dearer than recent movement by ${pts(gap)}: the normal state, sellers of options are paid for risk.`
        : `Options are cheaper than recent movement by ${pts(-gap).replace("+", "")}: unusual. It tends to happen after a burst of movement, before options catch up.`,
      both ? `In the period shown, options were dearer than movement on ${Math.round(dear / both * 100)}% of days.` : "",
      `Implied volatility is ${level(si.rank)} for this period (${ord(si.rank)} percentile); its peak was ${pct(si.hi)} on ${day(xs[si.hiI])}.`,
    ];
  };

  E.vrp = (o) => {
    const [a, b] = window_(o), r = series(o, "Options rich"), c = series(o, "Options cheap");
    const v = r.map((x, i) => (fin(x) && x !== 0 ? x : fin(c[i]) && c[i] !== 0 ? c[i] : fin(x) ? x : c[i]));
    const s = stats(v, a, b);
    if (!s) return [];
    const pos = s.w.filter((x) => x > 0).length / s.n;
    return [
      `The premium today is ${pts(s.last)}: options are ${s.last >= 0 ? "dearer" : "cheaper"} than the movement that actually happened.`,
      `It was above zero on ${Math.round(pos * 100)}% of the days shown, so today is ${(s.last >= 0) === (pos >= 0.5) ? "the usual state" : "the unusual state"}.`,
      "Above zero (blue) is normal. Below zero (red) is rare and usually follows a sudden move.",
    ];
  };

  E.term = (o) => {
    const t = (o.series || []).find((s) => s.name === "Today");
    if (!t || !t.data || t.data.length < 2) return [];
    const p = t.data.map((d) => ({ d: xv(d), v: yv(d), n: nameOf(d) })).filter((x) => fin(x.d) && fin(x.v)).sort((x, y) => x.d - y.d);
    const near = p[0], far = p[p.length - 1], slope = far.v - near.v;
    const wk = (o.series || []).find((s) => s.name === "A week ago");
    const mean = (arr) => arr.reduce((x, y) => x + y, 0) / arr.length;
    const wkv = wk ? wk.data.map(yv).filter(fin) : [];
    return [
      `The nearest expiry (${near.d} days) is priced at ${pct(near.v)} and the farthest (${far.d} days) at ${pct(far.v)}.`,
      slope >= 0.003 ? "The curve rises from near to far: the normal shape. Nothing special is priced for the coming days."
        : slope <= -0.003 ? "The curve falls from near to far (inverted): traders expect something before the near expiry, such as results or a policy decision."
          : "Near and far are priced about the same: a flat curve, nothing special expected soon.",
      wkv.length ? `Against a week ago, options overall are ${mean(p.map((x) => x.v)) > mean(wkv) ? "dearer" : "cheaper"} by about ${pts(Math.abs(mean(p.map((x) => x.v)) - mean(wkv))).replace("+", "")}.` : "",
    ];
  };

  function interp(points, x) {                     // points: [[x, y]] sorted by x
    for (let i = 1; i < points.length; i++) {
      const [x0, y0] = points[i - 1], [x1, y1] = points[i];
      if (x0 <= x && x <= x1) return x1 === x0 ? y0 : y0 + (y1 - y0) * (x - x0) / (x1 - x0);
    }
    return null;
  }
  E.smile = (o) => {
    const out = [];
    const ss = (o.series || []).filter((s) => (s.data || []).length > 4);
    ss.slice(0, 3).forEach((s, k) => {
      const p = s.data.map((d) => [xv(d), yv(d)]).filter((d) => fin(d[0]) && fin(d[1])).sort((x, y) => x[0] - y[0]);
      const atm = interp(p, 0), dn = interp(p, -0.05), up = interp(p, 0.05);
      if (!fin(atm)) return;
      if (k === 0) out.push(`Nearest expiry (${s.name}): options at the price cost ${pct(atm)} IV.`);
      if (fin(dn) && fin(up)) {
        out.push(`${k === 0 ? "For it" : s.name}, puts 5% below the price cost ${pct(dn)} and calls 5% above cost ${pct(up)}: ` +
          (dn - up > 0.01 ? "protection against a fall is in demand (the usual lopsided smile)." : up - dn > 0.01 ? "upside calls cost more, which is unusual: traders are chasing a rise." : "both sides cost about the same: no strong fear either way."));
      }
    });
    if (out.length) out.push("A steeper left side means more fear of a fall. Very short expiries always show high wings; compare like with like.");
    return out;
  };

  E.rr = (o) => {
    const xs = xcat(o), [a, b] = window_(o), s = stats(series(o, 0), a, b);
    if (!s) return [];
    return [
      `The put-call gap (25-delta risk reversal) is ${pts(s.last, 2)} on ${day(xs[s.li])}: ${s.last < -0.005 ? "puts cost more than calls, people are paying for protection" : s.last > 0.005 ? "calls cost more than puts, people are chasing upside" : "calls and puts cost about the same"}.`,
      `That is ${level(s.rank)} for the period shown (${ord(s.rank)} percentile). For an index, a gap near zero or above means less fear than usual.`,
    ];
  };

  E.cmSpread = (o) => {
    const [a, b] = window_(o), up = series(o, 0), dn = series(o, 1);
    const v = up.map((x, i) => (fin(dn[i]) && dn[i] !== 0 ? dn[i] : x));
    const s = stats(v, a, b);
    if (!s) return [];
    const inv = s.w.filter((x) => x < 0).length / s.n;
    return [
      `The 60-day IV is ${pts(s.last, 2)} against the 30-day: the curve is ${Math.abs(s.last) < 0.005 ? "about flat (under half a point either way): nothing special is priced" : s.last < 0 ? "inverted (near dearer than far): something is expected soon" : "normal (far dearer than near)"}.`,
      `It was inverted on ${Math.round(inv * 100)}% of the days shown.`,
    ];
  };
  E.cmIv = (o) => {
    const [a, b] = window_(o), s30 = stats(series(o, "30 days"), a, b), s90 = stats(series(o, "90 days"), a, b);
    return s30 && s90 ? [`30-day IV ${pct(s30.last)} (${level(s30.rank)} for this period), 90-day IV ${pct(s90.last)}. When the 30-day line sits clearly above the 90-day, an event is near.`] : [];
  };

  E.cone = (o) => {
    const w = xcat(o), med = series(o, "Median"), now = series(o, "Today");
    const l10 = series(o, "10–90%lo"), b10 = series(o, "10–90%"), l25 = series(o, "25–75%lo"), b25 = series(o, "25–75%");
    if (!w || !now) return [];
    const where = (i) => {
      const v = now[i]; if (!fin(v)) return null;
      const h90 = l10[i] + b10[i], h75 = l25[i] + b25[i];
      return v > h90 ? "above its usual range (top 10%)" : v > h75 ? "on the high side (top quarter)" : v < l10[i] ? "below its usual range (bottom 10%)" : v < l25[i] ? "on the low side (bottom quarter)" : "in its normal range";
    };
    const lines = w.map((lab, i) => (fin(now[i]) ? `${lab}: ${pct(now[i])} realised against a typical ${pct(med[i])}, ${where(i)}.` : "")).filter(Boolean);
    const hot = w.filter((_, i) => /above|high/.test(where(i) || "")).length, cold = w.filter((_, i) => /below|low/.test(where(i) || "")).length;
    return [hot > cold ? "Recent movement is larger than usual for several windows." : cold > hot ? "Recent movement is smaller than usual for several windows." : "Recent movement is in its normal range for most windows.", ...lines,
      "Compare these with today's IV: options priced well above a window's realised vol are dear for that horizon."];
  };

  E.fan = (o) => {
    const xs = xcat(o), price = series(o, "Price"), up = series(o, "+1×"), dn = series(o, "−1×"), up2 = series(o, "+2×"), dn2 = series(o, "−2×");
    const sp = stats(price, 0, price.length - 1);
    let e = up.length - 1; while (e >= 0 && !fin(up[e])) e--;
    if (!sp || e < 0) return [];
    const P = sp.last;
    return [
      `Price ${num(P)}. By ${day(xs[e])}, options price a ±1× range of ${num(dn[e])} to ${num(up[e])} (${spct(dn[e] / P - 1)} / ${spct(up[e] / P - 1)}).`,
      fin(up2[e]) ? `The ±2× range, ${num(dn2[e])} to ${num(up2[e])}, is what options see as unlikely.` : "",
      "If the price ends inside the ±1× range, the move was no bigger than priced. The line above the chart says how often that held in the past.",
    ];
  };

  E.sc = (o) => {
    const xs = xcat(o), v = series(o, 0);
    const lines = (xs || []).map((lab, i) => (fin(v[i]) ? `${lab} to expiry: the price ended inside the priced move ${pct(v[i], 0)} of the time.` : "")).filter(Boolean);
    return lines.length ? [...lines, "About 57% is what a fairly priced straddle gives. Well above = options over-priced moves; well below = moves were bigger than priced."] : [];
  };

  E.scat = (o) => {
    const s = (o.series || []).find((x) => x.type === "scatter");
    if (!s) return [];
    const p = s.data.map((d) => [xv(d), yv(d)]).filter((d) => fin(d[0]) && fin(d[1]));
    const over = p.filter((d) => Math.abs(d[1]) > d[0]).length;
    return p.length ? [`Each dot is one day: across, the move options priced; up, the move that happened. ${over} of ${p.length} days (${Math.round(over / p.length * 100)}%) moved more than priced (above the diagonal).`] : [];
  };

  E.xdec = (o) => {
    const xs = xcat(o), s = series(o, "Straddle"), path = series(o, "√time path"), st = stats(s, 0, s.length - 1);
    if (!st) return [];
    const pv = path[st.li];
    return [
      `The at-the-money straddle (call + put) costs ₹${num(st.last, 1)} on ${day(xs[st.li])}, down from ₹${num(st.first, 1)} at the start of this expiry.`,
      fin(pv) ? (st.last > pv ? `That is above the ₹${num(pv, 1)} that time decay alone would leave: the market has added fear, or the price has moved.` : `That is below the ₹${num(pv, 1)} that time decay alone would leave: the expiry has been calmer than priced.`) : "",
    ];
  };

  E.xpay = (o) => {
    const xs = xcat(o), v = series(o, 0);
    if (!xs || !v) return [];
    let m = -1; v.forEach((x, i) => { if (fin(x) && (m < 0 || x > v[m])) m = i; });
    return m >= 0 ? [`At settlement, option buyers would collect the most at strike ${xs[m]} (₹${num(v[m])}). Most other strikes pay little: on most expiries, sellers keep most of what buyers paid.`] : [];
  };

  E.mvEst = (o) => {
    const [a, b] = window_(o), s = stats(series(o, "Close-to-close"), a, b);
    return s ? [`Realised volatility (close to close) is ${pct(s.last)}, ${level(s.rank)} for the period shown. The other two lines use the day's high and low too, and usually agree.`,
      "Higher means bigger daily swings: divide by 16 for the size of a typical day."] : [];
  };
  E.mvGap = (o) => {
    const xs = xcat(o), [a, b] = window_(o), v = series(o, 0), s = stats(v, a, b);
    if (!s) return [];
    let m = -1; for (let i = a; i <= b; i++) if (fin(v[i]) && (m < 0 || Math.abs(v[i]) > Math.abs(v[m]))) m = i;
    const ups = s.w.filter((x) => x > 0).length;
    return [`Last open: ${spct(s.last, 2)} against the previous close. The biggest gap in this period was ${spct(v[m], 2)} on ${day(xs[m])}.`,
      `${ups} of ${s.n} sessions opened higher. Big gaps mean news arrived outside market hours (global cues, results after the close).`];
  };
  E.mvComp = (o) => {
    const [a, b] = window_(o), r = stats(series(o, 0), a, b), bw = stats(series(o, 1), a, b);
    if (!r) return [];
    const tight = r.last < 0.2;
    return [`The last 20 days' range ranks at the ${ord(r.last)} percentile of the past year${bw ? `, band width at the ${ord(bw.last)}` : ""}: ${tight ? "an unusually tight, quiet stretch" : r.last > 0.8 ? "an unusually wide, lively stretch" : "a normal range"}.`,
      tight ? "Quiet stretches often come before a bigger move, but the app's own test found no reliable edge over what options already price." : ""];
  };

  E.oi = (o, ctx) => {
    const ks = ycat(o), c = series(o, "Calls"), p = series(o, "Puts");
    if (!ks || !c || !p) return [];
    const num_ = (k) => +String(k).replace(/,/g, "");
    const cs = (o.series || []).find((s) => s.name === "Calls");
    const pi = cs && cs.markLine && cs.markLine.data && cs.markLine.data[0] ? cs.markLine.data[0].yAxis : null;
    const price = fin(+pi) && ks[+pi] !== undefined ? num_(ks[+pi]) : null;
    let ci = -1, qi = -1;
    c.forEach((v, i) => { if (fin(v) && (ci < 0 || v > c[ci])) ci = i; });
    p.forEach((v, i) => { if (fin(v) && (qi < 0 || Math.abs(v) > Math.abs(p[qi]))) qi = i; });
    const change = ctx && /change/i.test(ctx.view || "");
    const away = (k) => (price ? ` (${spct(num_(k) / price - 1)} from the price)` : "");
    if (change) return [`Today's change: the most call positions were ${c[ci] >= 0 ? "added" : "cut"} at ${ks[ci]}${away(ks[ci])}, the most put positions at ${ks[qi]}${away(ks[qi])}.`,
      "New calls above the price add to a ceiling; new puts below it add to a floor."];
    const tc = c.filter(fin).reduce((x, y) => x + y, 0), tp = p.filter(fin).reduce((x, y) => x + Math.abs(y), 0);
    const cw = num_(ks[ci]), pw = num_(ks[qi]);
    return [
      `Biggest pile of calls: ${ks[ci]}${away(ks[ci])}, the call wall. Biggest pile of puts: ${ks[qi]}${away(ks[qi])}, the put wall.`,
      price ? (cw === pw ? `The biggest call and put piles are both at ${ks[ci]}, ${cw > price ? "above" : cw < price ? "below" : "at"} the price (${num(price)}): the strike option sellers defend from both sides.`
        : pw < price && price < cw ? `The price (${num(price)}) sits between the two walls: option sellers defend both, so moves often slow near them.`
        : price >= cw ? "The price is at or above the call wall: sellers of those calls are under pressure." : "The price is at or below the put wall: sellers of those puts are under pressure.") : "",
      tp + tc ? `Across these strikes, puts / calls = ${(tp / tc).toFixed(2)}. Walls are tendencies, not guarantees: they move as positions change.` : "",
    ];
  };

  E.gprof = (o) => {
    const s = (o.series || [])[0];
    if (!s) return [];
    const pts_ = s.data.map((d) => [xv(d), yv(d)]).filter((d) => fin(d[0]) && fin(d[1])).sort((x, y) => x[0] - y[0]);
    const ml = (s.markLine && s.markLine.data || []).map((d) => d.xAxis).filter((v) => fin(+v) && +v > 0).map(Number);
    const price = ml[0], flip = ml[1];
    const g = fin(price) ? interp(pts_, price) : null;
    if (!fin(g)) return [];
    return [
      `At today's price (${num(price)}), hedgers' net gamma is ${g >= 0 ? "positive" : "negative"} (${num(g)} ₹ cr per 1% move): their hedging ${g >= 0 ? "calms moves (they sell rallies and buy dips)" : "adds to moves (they chase the price)"}.`,
      fin(flip) ? `It flips at about ${num(flip)} (${spct(flip / price - 1)} from the price). Past the flip, hedging ${g >= 0 ? "would start to add to moves" : "would start to calm moves"}.` : "",
    ];
  };
  E.gmap = (o) => {
    const ks = ycat(o), c = series(o, 0), p = series(o, 1);
    if (!ks) return [];
    let m = -1; ks.forEach((_, i) => { const t = Math.abs(c[i] || 0) + Math.abs(p[i] || 0); if (m < 0 || t > Math.abs(c[m] || 0) + Math.abs(p[m] || 0)) m = i; });
    return m >= 0 ? [`The most hedging sits at strike ${ks[m]}: near it, option sellers' hedging is heaviest, and price often slows or pins there close to expiry.`] : [];
  };
  E.ghist = (o) => {
    const xs = xcat(o), [a, b] = window_(o), v = series(o, "Hedgers' net"), s = stats(v, a, b);
    if (!s) return [];
    let run = 0; for (let i = s.li; i >= a && fin(v[i]) && (v[i] >= 0) === (s.last >= 0); i--) run++;
    const neg = s.w.filter((x) => x < 0).length / s.n;
    return [`Hedgers are net ${s.last >= 0 ? "long" : "short"} gamma (${num(s.last)} ₹ cr per 1%) on ${day(xs[s.li])}, for the last ${run} session${run === 1 ? "" : "s"} in a row.`,
      `They were short gamma on ${Math.round(neg * 100)}% of the days shown. Long stretches of short gamma come with bigger daily swings.`];
  };

  E.pcr = (o) => {
    const xs = xcat(o), [a, b] = window_(o), d = stats(series(o, "PCR daily"), a, b), avg = series(o, "10-day average");
    if (!d) return [];
    const m = avg[d.li];
    return [`Put-call ratio ${d.last.toFixed(2)} on ${day(xs[d.li])}${fin(m) ? ` against a 10-day average of ${m.toFixed(2)}` : ""}: ${level(d.rank)} for the period shown.`,
      fin(m) ? (d.last < m ? "Fewer puts relative to calls than lately." : "More puts relative to calls than lately.") : "",
      "In India a high ratio mostly reflects put writing (sellers expecting support), so read it as crowding, not as a signal."];
  };
  E.toi = (o) => {
    const [a, b] = window_(o), s = stats(series(o, 0), a, b);
    return s ? [`Total options open interest is ${spct(s.last / s.first - 1, 0)} over the period shown and ${level(s.rank)} for it. Rising open interest = new money coming in; falling = positions being closed.`] : [];
  };

  E.carry = (o) => {
    const xs = xcat(o), [a, b] = window_(o), s = stats(series(o, 0), a, b);
    if (!s) return [];
    const ml = ((o.series || [])[0].markLine || {}).data || [];
    const ref = ml[0] && fin(+ml[0].yAxis) ? +ml[0].yAxis : null;
    return [`The futures premium is ${pct(s.last)} a year on ${day(xs[s.li])}${fin(ref) ? `, against the dashed reference at ${pct(ref)}` : ""}: ${level(s.rank)} for the period shown.`,
      s.last < 0 ? "A discount (futures below spot) shows selling pressure." : fin(ref) && s.last > ref * 1.3 ? "Well above the reference: eager buyers are paying up for futures." : "A normal cost of carry: nothing unusual in futures pricing."];
  };
  E.calc = (o) => {
    const [a, b] = window_(o), r = stats(series(o, "Roll rate"), a, b);
    return r ? [`Rolling into next month costs ${pct(r.last)} a year, ${level(r.rank)} for the period shown. A dear roll means traders are keen to keep their long positions.`] : [];
  };
  E.foi = (o) => {
    const [a, b] = window_(o), v = series(o, 0), s = stats(v, a, b);
    if (!s) return [];
    const k5 = back(v, s.li, 5);
    return [`Futures open interest ${num(s.last)}${fin(k5) ? `, ${spct(s.last / k5 - 1, 1)} over 5 sessions` : ""}; ${level(s.rank)} for the period shown.`,
      "Read it with the price: price and open interest both up = long build-up; price down with OI up = short build-up. The Futures tab's 30-session table labels each day."];
  };
  E.roll = (o) => {
    const xs = xcat(o), v = series(o, 0), s = stats(v, 0, v.length - 1);
    if (!s) return [];
    const avg = s.w.reduce((x, y) => x + y, 0) / s.n;
    return [`Before the ${day(xs[s.li])} expiry, ${pct(s.last, 0)} of positions had moved to the next month, against an average of ${pct(avg, 0)} across the expiries shown.`,
      s.last > avg ? "Higher than usual: traders are keeping their bets." : "Lower than usual: traders are closing rather than carrying positions."];
  };

  function groups(o, label, fmt) {
    const xs = xcat(o), [a, b] = window_(o);
    return (o.series || []).filter((s) => s.name).map((s) => {
      const v = series(o, s.name), st = stats(v, a, b);
      if (!st) return "";
      const k5 = back(v, st.li, 5);
      return `${s.name}: ${fmt(st.last)}, ${level(st.rank)} for the period shown${fin(k5) ? ` (5 sessions ago ${fmt(k5)})` : ""}.`;
    }).filter(Boolean).concat(xs ? [`Period: ${period(o)}.`] : []);
  }
  E.ls = (o) => {
    const fii = stats(series(o, "FII"), ...window_(o));
    return [fii ? `FIIs hold ${pct(fii.last, 0)} of their index futures as longs, so ${pct(1 - fii.last, 0)} are short.` : "",
      ...groups(o, "", (v) => pct(v, 0) + " long"),
      "FIIs and clients usually sit on opposite sides. Both at extremes together has often come before a turn, but not every time."];
  };
  E.net = (o) => [...groups(o, "", (v) => `${v >= 0 ? "net long" : "net short"} ${num(Math.abs(v))} contracts`), "The trend over weeks matters more than one day."];
  E.opt = (o) => [...groups(o, "", (v) => `${v >= 0 ? "net bought calls over puts" : "net bought puts over calls"} by ${num(Math.abs(v))}`), "Net puts = positioned for a fall or hedged; net calls = positioned for a rise."];

  E.fd = (o) => {
    const xs = xcat(o), [a, b] = window_(o), f = series(o, "FII"), d = series(o, "DII"), sf = stats(f, a, b), sd = stats(d, a, b);
    if (!sf) return [];
    const sum = (s) => s.w.reduce((x, y) => x + y, 0);
    let run = 0; for (let i = sf.li; i >= a && fin(f[i]) && (f[i] >= 0) === (sf.last >= 0); i--) run++;
    const cr = (v) => `₹${num(Math.abs(v))} cr`;
    return [`On ${day(xs[sf.li])}, FIIs ${sf.last >= 0 ? "bought" : "sold"} ${cr(sf.last)}${sd ? ` and DIIs ${sd.last >= 0 ? "bought" : "sold"} ${cr(sd.last)}` : ""}.`,
      `Over the period shown (${period(o)}), FIIs net ${sum(sf) >= 0 ? "bought" : "sold"} ${cr(sum(sf))}${sd ? ` and DIIs net ${sum(sd) >= 0 ? "bought" : "sold"} ${cr(sum(sd))}` : ""}.`,
      `FIIs have ${sf.last >= 0 ? "bought" : "sold"} on the last ${run} session${run === 1 ? "" : "s"} in a row. One day says little; a long run on one side says a lot.`];
  };
  E.fc = (o) => {
    const [a, b] = window_(o), f = stats(series(o, "FII"), a, b), d = stats(series(o, "DII"), a, b);
    return f ? [`Since the start of this chart, FIIs have net ${f.last >= 0 ? "bought" : "sold"} ₹${num(Math.abs(f.last))} cr${d ? ` and DIIs ₹${num(Math.abs(d.last))} cr (${d.last >= 0 ? "bought" : "sold"})` : ""}.`,
      "A line sloping down = steady selling; up = steady buying."] : [];
  };

  E.macro = (o) => {
    const ks = ycat(o), v = series(o, 0);
    if (!ks || !v) return [];
    const p = ks.map((k, i) => [k, v[i]]).filter((x) => fin(x[1])).sort((x, y) => y[1] - x[1]);
    if (!p.length) return [];
    const near = p.filter((x) => x[1] < 1.2).map((x) => x[0]);
    return [`It moves most on: ${p.slice(0, 3).map((x) => `${x[0]} (${x[1].toFixed(1)}× a normal day)`).join(", ")}.`,
      near.length ? `${near.join(", ")} move it about as much as an ordinary day (under 1.2×).` : "",
      "The dashed line at 1× is a normal day. Small samples, and each event overlaps with other news: a guide to scale, not a forecast."];
  };

  E.map = (o) => {
    const dots = [];
    (o.series || []).filter((s) => s.type === "scatter").forEach((s) => (s.data || []).forEach((d) => { const v = d.value || d; if (fin(v[0]) && fin(v[1])) dots.push({ n: d.name, x: v[0], y: v[1] }); }));
    if (!dots.length) return [];
    const dear = dots.filter((d) => d.x > 0.8).sort((a, b) => b.x - a.x), cheap = dots.filter((d) => d.x < 0.2).sort((a, b) => a.x - b.x);
    const n = dots.find((d) => d.n === "NIFTY");
    return [n ? `NIFTY's options are at the ${ord(n.x)} percentile of their year: ${level(n.x)}.` : "",
      dear.length ? `Dearest against their own history: ${dear.slice(0, 4).map((d) => d.n).join(", ")}.` : "No instrument's options are at a yearly extreme on the dear side.",
      cheap.length ? `Cheapest: ${cheap.slice(0, 4).map((d) => d.n).join(", ")}.` : "",
      `${dots.filter((d) => d.x > 0.5).length} of ${dots.length} instruments have options dearer than the middle of their year. When most are dear at once, the whole market is nervous.`];
  };

  E.bvol = (o) => {
    const [a, b] = window_(o), d = stats(series(o, "Dear"), a, b), c = stats(series(o, "Cheap"), a, b);
    return d && c ? [`${pct(d.last, 0)} of F&O stocks have unusually dear options and ${pct(c.last, 0)} unusually cheap ones.`,
      d.last > 0.25 ? "Many stocks are dear at once: a market-wide worry, not stock news." : "Few stocks are dear at once: any nervousness is stock-specific, not market-wide."] : [];
  };
  E.bpos = (o) => {
    const [a, b] = window_(o);
    const p = (o.series || []).map((s) => [s.name, stats(series(o, s.name), a, b)]).filter((x) => x[1]);
    if (!p.length) return [];
    p.sort((x, y) => y[1].last - x[1].last);
    return [`Today the most common futures read across F&O stocks is ${p[0][0].toLowerCase()} (${pct(p[0][1].last, 0)} of stocks).`,
      `Shares: ${p.map((x) => `${x[0].toLowerCase()} ${pct(x[1].last, 0)}`).join(", ")}. Build-ups = new positions; covering and unwinding = positions being closed.`];
  };
  const disp = (o) => {
    const [a, b] = window_(o), i = stats(series(o, "Implied"), a, b), r = stats(series(o, "Realised"), a, b);
    return i && r ? [`Options price the index's stocks to move together at ${i.last.toFixed(2)} (implied correlation), against ${r.last.toFixed(2)} actually realised.`,
      i.last > r.last ? "Implied above realised: index options are dear against their stocks, the usual state." : "Implied below realised: stocks are moving together more than options price, often in a sell-off.",
      `Implied correlation is ${level(i.rank)} for the period shown. High = stocks moving as one block (fear); low = a stock-picker's market.`] : [];
  };

  E.spark = (o) => {
    const xs = xcat(o), v = series(o, 0), s = stats(v, ...window_(o));
    return s ? [`From ${day(xs[s.fi])} to ${day(xs[s.li])} the price moved ${spct(s.last / s.first - 1)}, from ${num(s.first, 1)} to ${num(s.last, 1)}.`,
      `It is ${spct(s.last / s.hi - 1)} from the period's high (${num(s.hi, 1)}, ${day(xs[s.hiI])}) and ${spct(s.last / s.lo - 1)} from its low.`] : [];
  };

  // generic: any other chart, from its own series and axis
  function generic(o) {
    const xs = xcat(o), [a, b] = window_(o);
    const f = (((o.yAxis || [])[0] || {}).axisLabel || {}).formatter;
    const fmt = (v) => { try { return typeof f === "function" ? f(v) : num(v, Math.abs(v) < 10 ? 2 : 0); } catch (e) { return num(v, 2); } };
    if (!xs) return [];
    const dated = /^\d{4}-\d{2}-\d{2}$/.test(String(xs[b]));
    const out = (o.series || []).filter((s) => s.type === "line" || s.type === "bar").slice(0, 3).map((s, k) => {
      const st = stats(series(o, k), a, b);
      if (!st) return "";
      const nm = s.name || "The line";
      return dated ? `${nm}: ${fmt(st.last)} at ${day(xs[st.li])}, ${level(st.rank)} for the period shown (high ${fmt(st.hi)} on ${day(xs[st.hiI])}, low ${fmt(st.lo)} on ${day(xs[st.loI])}).`
        : `${nm}: ${fmt(st.last)} now, ${level(st.rank)} against the rest of the chart (high ${fmt(st.hi)}, low ${fmt(st.lo)}).`;
    }).filter(Boolean);
    return out.length ? [...out, ...(dated ? [`Period: ${period(o)}.`] : [])] : [];
  }

  // the sector vol board: many small charts, one per sector; items = [{name, values}]
  function sectors(items) {
    const r = items.map((it) => { const st = stats(it.values.map((v) => (fin(+v) ? +v : null)), 0, it.values.length - 1); return st ? { n: it.name, v: st.last, p: st.rank } : null; }).filter(Boolean);
    if (!r.length) return [];
    const byRank = [...r].sort((x, y) => y.p - x.p), byLevel = [...r].sort((x, y) => y.v - x.v);
    const hot = byRank.filter((x) => x.p > 0.8);
    return [
      hot.length ? `${hot.length} of ${r.length} sectors are moving more than usual for their own year: ${hot.slice(0, 5).map((x) => `${x.n} (${pct(x.v, 0)})`).join(", ")}.` : `No sector is moving unusually for its own year.`,
      `Calmest against their own year: ${byRank.slice(-3).reverse().map((x) => `${x.n} (${pct(x.v, 0)})`).join(", ")}.`,
      `Most volatile in absolute terms: ${byLevel.slice(0, 3).map((x) => `${x.n} (${pct(x.v, 0)} a year)`).join(", ")}.`,
      "When most sectors run hot together, the whole market is nervous; when one does, it is that sector's news.",
    ];
  }

  function explain(id, o, ctx) {
    if (!o) return [];
    let f = E[id];
    if (!f && /^disp_/.test(id)) f = disp;
    if (!f && /^sp_/.test(id)) f = null;
    let lines = [];
    try { lines = f ? f(o, ctx || {}) : generic(o); } catch (e) { lines = []; }
    if (!lines.filter(Boolean).length) try { lines = generic(o); } catch (e) { lines = []; }
    return lines.filter((x) => x && String(x).trim());
  }

  // ---------------------------------------------------------------- the button and the panel on each card
  const KEY = "ml.explain";
  let OPEN;
  try { OPEN = new Set(JSON.parse(localStorage.getItem(KEY) || "[]")); } catch (e) { OPEN = new Set(); }
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify([...OPEN])); } catch (e) { /* a private window: kept for this visit only */ } };
  const titleOf = (card) => ((card.querySelector(".card-h h3") || {}).textContent || "").split("\n")[0].trim();
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const hooked = new WeakSet();
  const queued = new WeakSet();

  function render(card) {
    const panel = card.querySelector(":scope > .explain");
    if (!panel || panel.hidden) return;
    const charts = [...card.querySelectorAll(".chart")].filter((el) => root.echarts && root.echarts.getInstanceByDom(el));
    const view = ((card.querySelector(".seg button.on") || {}).textContent || "").trim();
    const sec = charts.filter((el) => /^sec\d+$/.test(el.id));
    const blocks = sec.length > 1 ? [sectors(sec.map((el) => ({ name: (() => { const td = ((el.closest("tr") || {}).cells || [])[0]; return td ? (td.firstChild && td.firstChild.nodeType === 3 ? td.firstChild.textContent.trim() : td.textContent.trim()) : el.id; })(),
      values: (root.echarts.getInstanceByDom(el).getOption().series[0].data || []).map(yv) })))].filter((l) => l.length).map((lines) => `<ul>${lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`)
      : charts.slice(0, 3).map((el) => {
      const c = root.echarts.getInstanceByDom(el);
      const lines = explain(el.id, c.getOption(), { view });
      return lines.length ? `<ul>${lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : "";
    }).filter(Boolean);
    const live = root.MLLive && root.MLLive.state && root.MLLive.state.mode === "live";
    const t = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    panel.innerHTML = (blocks.join("") || `<p>No numbers on this chart to read yet.</p>`) +
      `<p class="explain-foot">Written from the numbers on this chart as shown${live ? `, live, updated ${t}` : ""}. Change the period or zoom, and this rewrites itself. It describes; it does not forecast.</p>`;
  }
  function schedule(card) {
    if (queued.has(card)) return;
    queued.add(card);
    (root.requestAnimationFrame || setTimeout)(() => { queued.delete(card); render(card); });
  }

  function attach(el, c) {
    const card = el && el.closest && el.closest("section.card");
    if (!card || !c) return;
    if (!card.querySelector(":scope > .explain")) {
      const key = titleOf(card);
      const panel = document.createElement("div");
      panel.className = "explain";
      panel.hidden = !OPEN.has(key);
      const how = card.querySelector(":scope > details.howto");
      card.insertBefore(panel, how || null);
      const tools = card.querySelector(".card-tools");
      const btn = document.createElement("button");
      btn.className = "icon-btn explain-btn";
      btn.type = "button";
      btn.title = "Explain this chart in plain words, from the numbers it shows now";
      btn.setAttribute("aria-expanded", String(!panel.hidden));
      btn.textContent = "Explain";
      btn.onclick = () => {
        panel.hidden = !panel.hidden;
        btn.setAttribute("aria-expanded", String(!panel.hidden));
        btn.classList.toggle("on", !panel.hidden);
        if (panel.hidden) OPEN.delete(key); else OPEN.add(key);
        save();
        render(card);
      };
      btn.classList.toggle("on", !panel.hidden);
      if (tools) tools.prepend(btn);
      else if (card.querySelector(".card-h")) card.querySelector(".card-h").appendChild(btn);
      else { const row = document.createElement("div"); row.className = "explain-row"; row.appendChild(btn); card.insertBefore(row, panel); }
    }
    if (!hooked.has(c)) {
      hooked.add(c);
      ["datazoom", "legendselectchanged", "restore"].forEach((ev) => c.on(ev, () => schedule(card)));
    }
    schedule(card);
  }

  const api = { explain, attach, sectors, _level: level };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Explain = api;
})(typeof window !== "undefined" ? window : globalThis);
