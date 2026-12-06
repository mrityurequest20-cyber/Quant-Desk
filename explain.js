/* MarketLens: "Explain" on every chart. A plain-language reading written from the numbers the chart is showing right
   now, in four parts: what the chart shows, what it says now, what that means, and what to watch next. Nothing is
   stored text: the period on screen (the 3M..All buttons, or a zoom) and, in the session, every live refresh rewrite it.

   explain(id, option, ctx) -> {now:[], means:[], watch:[]}   pure: an ECharts option in, sentences out (tested)
   attach(el, chartInstance)                                  adds the "Explain" button to the chart's card */
(function (root) {
  "use strict";

  // ---------------------------------------------------------------- helpers
  const fin = (v) => typeof v === "number" && isFinite(v);
  const yv = (d) => (Array.isArray(d) ? d[1] : d && typeof d === "object" ? (Array.isArray(d.value) ? d.value[1] : d.value) : d);
  const xv = (d) => (Array.isArray(d) ? d[0] : d && typeof d === "object" && Array.isArray(d.value) ? d.value[0] : null);
  const nameOf = (d) => (d && typeof d === "object" && !Array.isArray(d) ? d.name : Array.isArray(d) && typeof d[2] === "string" ? d[2] : null);
  const pct = (v, d = 1) => (fin(v) ? (v * 100).toFixed(d) + "%" : "—");
  const spct = (v, d = 1) => (fin(v) ? (v >= 0 ? "+" : "−") + Math.abs(v * 100).toFixed(d) + "%" : "—");
  const pts = (v, d = 1) => (fin(v) ? (v >= 0 ? "+" : "−") + Math.abs(v * 100).toFixed(d) + " pts" : "—");
  const apts = (v, d = 1) => (fin(v) ? Math.abs(v * 100).toFixed(d) + " pts" : "—");
  const num = (v, d = 0) => (fin(v) ? v.toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d }) : "—");
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const day = (s) => { const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s)); return m ? `${+m[3]} ${MON[+m[2] - 1]} ${m[1]}` : String(s); };
  const ord = (p) => { const n = Math.round(p * 100); const t = n % 100 >= 11 && n % 100 <= 13 ? "th" : ["th", "st", "nd", "rd"][n % 10] || "th"; return n + t; };
  const level = (p) => (!fin(p) ? "—" : p < 0.1 ? "very low" : p < 0.3 ? "on the low side" : p <= 0.7 ? "normal" : p <= 0.9 ? "on the high side" : "very high");
  const R = (now = [], means = [], watch = []) => ({ now, means, watch });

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
    return s ? (s.data || []).map(yv).map((v) => (v !== null && v !== "" && v !== "-" && fin(+v) ? +v : null)) : null;
  }
  function stats(vals, a, b) {               // over the window: last, first, high, low, rank of the last, median, quantiles
    if (!vals) return null;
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
    const sorted = [...w].sort((x, y) => x - y);
    const q = (p) => sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(p * (sorted.length - 1))))];
    const rank = w.length > 1 ? w.filter((v) => v < last).length / (w.length - 1) : null;
    return { last, li, first, fi, hi, hiI, lo, loI, rank, n: w.length, med: q(0.5), q10: q(0.1), q90: q(0.9), w };
  }
  const back = (vals, i, k) => { for (let j = i - k; j >= 0; j--) if (fin(vals[j])) return vals[j]; return null; };
  const period = (o) => { const xs = xcat(o); if (!xs || !xs.length) return ""; const [a, b] = window_(o); return `${day(xs[a])} to ${day(xs[b])}`; };
  function interp(points, x) {                     // points: [[x, y]] sorted by x
    for (let i = 1; i < points.length; i++) {
      const [x0, y0] = points[i - 1], [x1, y1] = points[i];
      if (x0 <= x && x <= x1) return x1 === x0 ? y0 : y0 + (y1 - y0) * (x - x0) / (x1 - x0);
    }
    return null;
  }
  const kNum = (k) => +String(k).replace(/,/g, "");

  // ---------------------------------------------------------------- one reader per chart (by its element id)
  const E = {};

  E.vix = (o) => {
    const xs = xcat(o), [a, b] = window_(o), v = series(o, 0), s = stats(v, a, b);
    if (!s) return R();
    const y = stats(v, Math.max(0, s.li - 252), s.li), m20 = back(v, s.li, 20);
    const yr = y && y.n > 200 && b - a > 300 ? `, and ${level(y.rank)} for the past year (${ord(y.rank)} percentile)` : "";
    const r = y && y.n > 200 ? y.rank : s.rank;
    return R([
      `India VIX is ${s.last.toFixed(1)} on ${day(xs[s.li])}: ${level(s.rank)} for the period shown (${ord(s.rank)} percentile)${yr}.`,
      `Divide by 16 for the daily move options expect: NIFTY is priced to move about ${(s.last / 16).toFixed(2)}% a day, about ${num(s.last / 16 * 250, 0)} points on a 25,000 NIFTY.`,
      fin(m20) ? `Over the last 20 sessions it has ${s.last > m20 ? "risen" : "fallen"} from ${m20.toFixed(1)} to ${s.last.toFixed(1)}.` : "",
      `Highest in this period: ${s.hi.toFixed(1)} on ${day(xs[s.hiI])}. Lowest: ${s.lo.toFixed(1)} on ${day(xs[s.loI])}.`,
    ], [
      (y && y.n > 200 ? "Against the past year, " : "") + (r > 0.7 ? "options are on the expensive side: buyers pay more for protection, and sellers are paid more for taking risk. The market expects bigger days than usual."
        : r < 0.3 ? "options are cheap and calm is priced in. Cheap protection is when a sudden shock hurts most, because few are hedged."
          : "fear is about normal: options price ordinary-sized days."),
      fin(m20) && Math.abs(s.last - m20) > 1.5 ? (s.last > m20 ? "Fear has been building over the past month: traders are paying up for protection." : "Fear has been draining away over the past month: the market is settling.") : "",
      "VIX moves opposite to NIFTY most of the time: it jumps when the market falls sharply and drifts lower in steady rallies.",
    ], [
      `Above ${s.q90.toFixed(1)} (the top 10% of this period) would mark real stress; below ${s.q10.toFixed(1)} (the bottom 10%) would mark complacency.`,
      "Before a big scheduled event (RBI, Budget, Fed, results season) VIX tends to rise, then drop once it passes: the IV crush.",
    ]);
  };

  E.ivrv = (o) => {
    const xs = xcat(o), [a, b] = window_(o), iv = series(o, "Implied 30d"), rv = series(o, "Realised 21d");
    const si = stats(iv, a, b), sr = stats(rv, a, b);
    if (!si || !sr) return R();
    let dear = 0, both = 0;
    for (let i = a; i <= b; i++) if (fin(iv[i]) && fin(rv[i])) { both++; if (iv[i] > rv[i]) dear++; }
    const gap = si.last - sr.last;
    return R([
      `Options charge ${pct(si.last)} a year (implied volatility, the blue line) against ${pct(sr.last)} of actual movement over the last 21 sessions (realised, the orange line).`,
      `The gap is ${pts(gap)}. In the period shown, options were dearer than movement on ${both ? Math.round(dear / both * 100) : "—"}% of days.`,
      `Implied volatility is ${level(si.rank)} for this period (${ord(si.rank)} percentile); its peak was ${pct(si.hi)} on ${day(xs[si.hiI])}.`,
    ], [
      gap < 0 ? "Options are cheaper than the movement the market has actually delivered. Option buyers are getting movement at a discount, and sellers are under-paid for the risk they carry. This rarely lasts: either the market calms down, or option prices rise to catch up."
        : gap > 0.04 ? "Options carry a large fear premium: traders expect much more movement than recently seen. That usually comes before a known event, or after a shock when the fear has not yet faded."
          : "Options are a little dearer than actual movement: the normal state, where option sellers earn a small premium for taking risk.",
      `In daily terms: options price about ${(si.last / 16 * 100).toFixed(2)}% a day; recent days have averaged about ${(sr.last / 16 * 100).toFixed(2)}%.`,
    ], [
      gap < 0 ? "Whether realised movement falls back below IV (calm returning) or IV rises to meet it (fear catching up)." : "Whether realised movement starts to rise towards IV: that would mean the fear priced in is coming true.",
      "The green line is India VIX, which tracks NIFTY's 30-day IV; the two usually move together.",
    ]);
  };

  E.vrp = (o) => {
    const [a, b] = window_(o), r = series(o, "Priced above actual"), c = series(o, "Priced below actual");
    if (!r || !c) return R();
    const v = r.map((x, i) => (fin(x) && x !== 0 ? x : fin(c[i]) && c[i] !== 0 ? c[i] : fin(x) ? x : c[i]));
    const s = stats(v, a, b);
    if (!s) return R();
    const pos = s.w.filter((x) => x > 0).length / s.n;
    return R([
      `The premium today is ${pts(s.last)}: options are ${s.last >= 0 ? "dearer" : "cheaper"} than the movement that actually happened.`,
      `It was above zero on ${Math.round(pos * 100)}% of the days shown; its median was ${pts(s.med)}.`,
    ], [
      (s.last >= 0) === (pos >= 0.5) ? "Today is the usual state for this instrument." : "Today is the unusual state for this instrument.",
      s.last >= 0 ? "Above zero, sellers of options are being paid more than the market has been moving: the insurance premium is intact." : "Below zero, option buyers have been getting more movement than they paid for. It usually follows a sudden burst of movement.",
    ], [
      "A swing from below zero back above it usually means the burst of movement is over and options are pricing calm again.",
    ]);
  };

  E.term = (o) => {
    const t = (o.series || []).find((s) => s.name === "Today" || s.name === "Now");
    if (!t || !t.data || !t.data.length) return R(["No expiry had usable option prices at the last close, so there is no curve to read today."],
      ["Options here are thinly traded: an IV from a handful of trades would mislead, so none is drawn."], []);
    const p = t.data.map((d) => ({ d: xv(d), v: yv(d), n: nameOf(d) })).filter((x) => fin(x.d) && fin(x.v)).sort((x, y) => x.d - y.d);
    if (p.length === 1) return R([`Only one expiry is listed here (${p[0].d} days), priced at ${pct(p[0].v)}: there is no curve to read yet.`],
      ["Thinly traded contracts often list a single month with usable prices. The curve appears once a second month trades."],
      ["Watch the Volatility page's IV history instead: it tracks this one expiry over time."]);
    if (p.length < 2) return R();
    const near = p[0], far = p[p.length - 1], slope = far.v - near.v;
    const other = (o.series || []).find((s) => s.name === "A week ago" || s.name === "Last close");
    const mean = (arr) => arr.reduce((x, y) => x + y, 0) / arr.length;
    const ov = other ? other.data.map(yv).filter(fin) : [];
    const cmp = other && other.name === "Last close" ? "the last close" : "a week ago";
    const shape = slope >= 0.003 ? "up" : slope <= -0.003 ? "down" : "flat";
    return R([
      `The nearest expiry (${near.d} days) is priced at ${pct(near.v)} and the farthest (${far.d} days) at ${pct(far.v)}: a ${shape === "up" ? "rising" : shape === "down" ? "falling (inverted)" : "flat"} curve.`,
      ov.length ? `Against ${cmp}, options overall are ${mean(p.map((x) => x.v)) > mean(ov) ? "dearer" : "cheaper"} by about ${apts(mean(p.map((x) => x.v)) - mean(ov))}.` : "",
    ], [
      shape === "up" ? "The normal shape: more time means more uncertainty, so later expiries cost a little more. Nothing special is priced for the coming days."
        : shape === "down" ? "Inverted: the near expiry costs more than the far ones, so traders expect something before it, such as results, a policy decision or a known risk. Near-term options lose that extra premium quickly once the event passes."
          : "Near and far are priced about the same: no particular event is priced in.",
    ], [
      "If the near end starts rising above the far end, an event is being priced: check the Calendar for what falls inside the near expiry.",
    ]);
  };
  E.liveTerm = E.term;

  E.smile = (o) => {
    const now = [];
    let first = null;
    const ss = (o.series || []).filter((s) => (s.data || []).length > 4);
    ss.slice(0, 3).forEach((s) => {
      const p = s.data.map((d) => [xv(d), yv(d)]).filter((d) => fin(d[0]) && fin(d[1])).sort((x, y) => x[0] - y[0]);
      const atm = interp(p, 0), dn = interp(p, -0.05), up = interp(p, 0.05);
      if (!fin(atm) || !fin(dn) || !fin(up)) return;
      if (!first) first = { dn, up, atm };
      now.push(`${s.name}: at the price ${pct(atm)}; 5% below (puts) ${pct(dn)}; 5% above (calls) ${pct(up)}.`);
    });
    if (!first) {                                     // strikes too few or too close together to read 5% either side
      const s0 = (o.series || []).map((s) => (s.data || []).map((d) => [xv(d), yv(d)]).filter((d) => fin(d[0]) && fin(d[1])).sort((x, y) => x[0] - y[0])).find((p) => p.length >= 2);
      if (!s0) return R(["No strikes traded with usable prices at the last close, so there is no smile to read."], ["Options here are thinly traded: prices from a handful of trades are not a reliable read of IV."], []);
      const atm = interp(s0, 0);
      return R([`${fin(atm) ? `At the price IV is ${pct(atm)}; ` : ""}the strikes with usable prices only span ${spct(s0[0][0], 1)} to ${spct(s0[s0.length - 1][0], 1)} from the price, too narrow to compare puts 5% below with calls 5% above.`],
        ["Options here are thinly traded away from the price, so the shape of the smile cannot be read reliably."], []);
    }
    const tilt = first.dn - first.up;
    return R(now, [
      tilt > 0.01 ? "Puts below the price cost more than calls above it: traders pay more to protect against a fall than to bet on a rise. That is the usual lopsided smile for Indian indices."
        : tilt < -0.01 ? "Calls above the price cost more than puts below it, which is unusual: traders are chasing a rise (a squeeze, or upside news expected)."
          : "Both sides cost about the same: no strong fear of a fall and no rush for upside.",
      "The lowest point sits near the current price; options get dearer the further their strike is from it. Very short expiries always show steep wings, so compare like with like.",
    ], [
      "A left side that steepens while the market falls means fear is accelerating; one that flattens in a rally means complacency is building.",
    ]);
  };

  E.liveSmile = (o) => {
    const s = (o.series || [])[0];
    if (!s) return R();
    const p = s.data.map((d) => [xv(d), yv(d)]).filter((d) => fin(d[0]) && fin(d[1])).sort((x, y) => x[0] - y[0]);
    if (p.length < 3) return R();
    let m = 0; p.forEach((d, i) => { if (d[1] < p[m][1]) m = i; });
    const K = p[m][0], dn = interp(p, K * 0.97), up = interp(p, K * 1.03);
    return R([
      `Right now the cheapest options are near strike ${num(K)}, at ${pct(p[m][1])} IV.`,
      fin(dn) && fin(up) ? `3% below that (${num(K * 0.97)}) puts cost ${pct(dn)}; 3% above (${num(K * 1.03)}) calls cost ${pct(up)}.` : "",
    ], [
      fin(dn) && fin(up) ? (dn - up > 0.01 ? "Protection against a fall is costing more than upside: the usual fear tilt." : up - dn > 0.01 ? "Upside calls are costing more than puts: traders are chasing a rise." : "Both sides cost about the same right now.") : "",
      "This is the live smile: it redraws on every refresh as option prices change.",
    ], ["A quick rise on the left side during a fall means traders are rushing for protection."]);
  };
  E.mcxSmile = E.liveSmile;

  E.rr = (o) => {
    const xs = xcat(o), [a, b] = window_(o), s = stats(series(o, 0), a, b);
    if (!s) return R();
    return R([
      `The put-call gap (25-delta risk reversal) is ${pts(s.last, 2)} on ${day(xs[s.li])}: ${level(s.rank)} for the period shown (${ord(s.rank)} percentile); its median was ${pts(s.med, 2)}.`,
    ], [
      s.last < -0.005 ? "Puts cost more than calls the same distance away: traders are paying for protection against a fall." : s.last > 0.005 ? "Calls cost more than puts: traders are chasing upside, which is unusual for an index." : "Calls and puts cost about the same.",
      s.rank > 0.7 ? "For an index, a gap this high (less negative than usual) means less fear than usual." : s.rank < 0.3 ? "A gap this low (more negative than usual) means more fear of a fall than usual." : "",
    ], [`Below ${pts(s.q10, 2)} (the most fearful 10% of this period) would mark heavy demand for protection.`]);
  };

  E.cmSpread = (o) => {
    const [a, b] = window_(o), up = series(o, 0), dn = series(o, 1);
    if (!up || !dn) return R();
    const v = up.map((x, i) => (fin(dn[i]) && dn[i] !== 0 ? dn[i] : x));
    const s = stats(v, a, b);
    if (!s) return R();
    const inv = s.w.filter((x) => x < -0.005).length / s.n;
    return R([
      `The 60-day IV is ${pts(s.last, 2)} against the 30-day.`,
      `It was clearly inverted (by more than half a point) on ${Math.round(inv * 100)}% of the days shown.`,
    ], [
      Math.abs(s.last) < 0.005 ? "About flat: nothing special is priced for the next month." : s.last < 0 ? "Inverted: the next month is priced as riskier than the one after it, so something is expected soon." : "Normal: the further month costs more, the usual shape.",
    ], ["A dip below zero ahead of a scheduled event, then a quick return above it after."]);
  };
  E.cmIv = (o) => {
    const [a, b] = window_(o), s30 = stats(series(o, "30 days"), a, b), s90 = stats(series(o, "90 days"), a, b);
    return s30 && s90 ? R([`30-day IV ${pct(s30.last)} (${level(s30.rank)} for this period); 90-day IV ${pct(s90.last)}.`],
      [s30.last > s90.last + 0.005 ? "The 30-day sits above the 90-day: near-term risk is priced above the longer run." : "The 30-day sits at or below the 90-day: the normal order."],
      ["The 30-day line crossing above the 90-day: an event is being priced."]) : R();
  };

  E.cone = (o) => {
    const w = xcat(o), med = series(o, "Median"), now = series(o, "Today");
    const l10 = series(o, "10–90%lo"), b10 = series(o, "10–90%"), l25 = series(o, "25–75%lo"), b25 = series(o, "25–75%");
    if (!w || !now || !l10) return R();
    const where = (i) => {
      const v = now[i]; if (!fin(v)) return null;
      const h90 = l10[i] + b10[i], h75 = l25[i] + b25[i];
      return v > h90 ? "above its usual range (top 10%)" : v > h75 ? "on the high side (top quarter)" : v < l10[i] ? "below its usual range (bottom 10%)" : v < l25[i] ? "on the low side (bottom quarter)" : "in its normal range";
    };
    const lines = w.map((lab, i) => (fin(now[i]) ? `${lab}: ${pct(now[i])} realised against a typical ${pct(med[i])}, ${where(i)}.` : "")).filter(Boolean);
    const hot = w.filter((_, i) => /above|high/.test(where(i) || "")).length, cold = w.filter((_, i) => /below|low/.test(where(i) || "")).length;
    return R(lines, [
      hot > cold ? "Recent movement is larger than usual for several windows: the market has been livelier than its history." : cold > hot ? "Recent movement is smaller than usual for several windows: a quiet stretch." : "Recent movement is in its normal range for most windows.",
      "Short windows (5d, 10d) react fast; long ones (126d, 252d) show the slow trend. Short hot and long normal = a recent burst, not a new regime.",
    ], ["Compare each window with today's IV for that horizon: options priced well above a window's realised vol are dear for it, well below are cheap."]);
  };

  E.fan = (o) => {
    const xs = xcat(o), price = series(o, "Price"), up = series(o, "+1×"), dn = series(o, "−1×"), up2 = series(o, "+2×"), dn2 = series(o, "−2×");
    if (!price || !up) return R();
    const sp = stats(price, 0, price.length - 1);
    let e = up.length - 1; while (e >= 0 && !fin(up[e])) e--;
    if (!sp || e < 0) return R();
    const P = sp.last;
    return R([
      `Price ${num(P)}. By ${day(xs[e])}, options price a ±1× range of ${num(dn[e])} to ${num(up[e])} (${spct(dn[e] / P - 1)} / ${spct(up[e] / P - 1)}).`,
      fin(up2[e]) ? `The ±2× range is ${num(dn2[e])} to ${num(up2[e])}.` : "",
    ], [
      "The ±1× range is the typical move options price until expiry (the at-the-money straddle). Historically the price has ended inside it a little more than half the time; the line above the chart gives this instrument's own rate.",
      "Ending outside ±2× is rare: it takes a genuine surprise.",
    ], [
      `A close above ${num(up[e])} or below ${num(dn[e])} at expiry means the move was bigger than options priced; sellers of the straddle would lose.`,
    ]);
  };

  E.sc = (o) => {
    const xs = xcat(o), v = series(o, 0);
    if (!xs || !v) return R();
    const lines = xs.map((lab, i) => (fin(v[i]) ? `${lab} to expiry: the price ended inside the priced move ${pct(v[i], 0)} of the time.` : "")).filter(Boolean);
    const avg = v.filter(fin).reduce((x, y) => x + y, 0) / Math.max(1, v.filter(fin).length);
    return R(lines, [
      "About 57% is what a fairly priced straddle gives (the straddle is the average absolute move, not a boundary).",
      avg > 0.62 ? "Above that: options here have tended to over-price moves, which favours option sellers." : avg < 0.52 ? "Below that: moves have tended to be bigger than priced, which favours option buyers." : "Close to fair: options here have priced moves about right.",
    ], []);
  };

  E.scat = (o) => {
    const s = (o.series || []).find((x) => x.type === "scatter");
    if (!s) return R();
    const p = s.data.map((d) => [xv(d), yv(d)]).filter((d) => fin(d[0]) && fin(d[1]));
    if (!p.length) return R();
    const over = p.filter((d) => Math.abs(d[1]) > d[0]).length;
    return R([`${over} of ${p.length} days (${Math.round(over / p.length * 100)}%) moved more than options priced for them (dots above the diagonal).`],
      ["Each dot is one day: across, the move options priced; up, the move that happened. Most dots below the diagonal = options usually over-price daily moves (sellers' edge); most above = under-price."], []);
  };

  E.xdec = (o) => {
    const xs = xcat(o), s = series(o, "Straddle"), path = series(o, "√time path");
    const st = stats(s, 0, (s || []).length - 1);
    if (!st) return R();
    const pv = path[st.li];
    return R([
      `The at-the-money straddle (call + put) costs ₹${num(st.last, 1)} on ${day(xs[st.li])}, down from ₹${num(st.first, 1)} at the start of this expiry (${spct(st.last / st.first - 1, 0)}).`,
      fin(pv) ? `Pure time decay alone would have taken it to ₹${num(pv, 1)}.` : "",
    ], [
      fin(pv) ? (st.last > pv ? "The straddle is above its time-decay path: the market has added fear, or the price has moved enough to keep it alive. Option sellers have earned less than time alone would give." : "The straddle is below its time-decay path: the expiry has been calmer than priced, and option sellers have earned more than time alone would give.") : "",
      "Options lose value every day just from time passing (theta), faster near expiry. The dashed path shows that decay with nothing else happening.",
    ], ["On the last days before expiry the decay is steepest: a straddle that holds its value then means the market expects a move."]);
  };

  E.xpay = (o) => {
    const xs = xcat(o), v = series(o, 0);
    if (!xs || !v) return R();
    let m = -1; v.forEach((x, i) => { if (fin(x) && (m < 0 || x > v[m])) m = i; });
    return m >= 0 ? R([`If it settled at today's price, option buyers would collect the most at strike ${xs[m]} (₹${num(v[m])}).`],
      ["Most strikes pay little or nothing at settlement: on most expiries, option sellers keep most of what buyers paid."], []) : R();
  };

  E.mvEst = (o) => {
    const [a, b] = window_(o), s = stats(series(o, "Close-to-close"), a, b);
    return s ? R([`Realised volatility (close to close, 21 sessions) is ${pct(s.last)}: ${level(s.rank)} for the period shown. A typical day is about ${(s.last / 16 * 100).toFixed(2)}%.`],
      ["The other two lines also use each day's high and low, so they catch intraday swings that closes miss. When they sit well above close-to-close, days have been swinging inside but closing near where they opened."],
      [`Above ${pct(s.q90)} (the top 10% of this period) would be an unusually volatile stretch.`]) : R();
  };
  E.mvGap = (o) => {
    const xs = xcat(o), [a, b] = window_(o), v = series(o, 0), s = stats(v, a, b);
    if (!s) return R();
    let m = -1; for (let i = a; i <= b; i++) if (fin(v[i]) && (m < 0 || Math.abs(v[i]) > Math.abs(v[m]))) m = i;
    const ups = s.w.filter((x) => x > 0).length;
    return R([`Last open: ${spct(s.last, 2)} against the previous close. The biggest gap in this period was ${spct(v[m], 2)} on ${day(xs[m])}. ${ups} of ${s.n} sessions opened higher.`],
      ["A gap means news arrived while the market was closed: global markets overnight, results after hours, policy announcements. Big gaps make intraday stop-losses less reliable."], []);
  };
  E.mvComp = (o) => {
    const [a, b] = window_(o), r = stats(series(o, 0), a, b), bw = stats(series(o, 1), a, b);
    if (!r) return R();
    return R([`The last 20 days' range ranks at the ${ord(r.last)} percentile of the past year${bw ? `, band width at the ${ord(bw.last)}` : ""}.`],
      [r.last < 0.2 ? "An unusually tight, quiet stretch. Quiet often comes before a bigger move, but the app's own test found no reliable edge over what options already price." : r.last > 0.8 ? "An unusually wide, lively stretch: the market has been covering a lot of ground." : "A normal range."], []);
  };

  function oiRead(o, ctx, live) {
    const ks = ycat(o);
    const cName = (o.series || []).some((s) => s.name === "Calls") ? "Calls" : "Calls added";
    const pName = (o.series || []).some((s) => s.name === "Puts") ? "Puts" : "Puts added";
    const c = series(o, cName), p = series(o, pName);
    if (!ks || !c || !p) return R();
    const cs = (o.series || []).find((s) => s.name === cName);
    const pi = cs && cs.markLine && cs.markLine.data && cs.markLine.data[0] ? cs.markLine.data[0].yAxis : null;
    const price = fin(+pi) && ks[+pi] !== undefined ? kNum(ks[+pi]) : null;
    let ci = -1, qi = -1;
    c.forEach((v, i) => { if (fin(v) && (ci < 0 || v > c[ci])) ci = i; });
    p.forEach((v, i) => { if (fin(v) && (qi < 0 || Math.abs(v) > Math.abs(p[qi]))) qi = i; });
    if (ci < 0 || qi < 0) return R();
    const away = (k) => (price ? ` (${spct(kNum(k) / price - 1)} from the price)` : "");
    const change = cName === "Calls added" || (ctx && /change/i.test(ctx.view || ""));
    if (change) {
      return R([`Since the last close, the most calls were ${c[ci] >= 0 ? "added" : "cut"} at ${ks[ci]}${away(ks[ci])} and the most puts ${p[qi] >= 0 ? "added" : "cut"} at ${ks[qi]}${away(ks[qi])}.`],
        ["New calls written above the price strengthen a ceiling; new puts written below it strengthen a floor. Positions cut at a strike weaken that level."],
        ["Walls moving up through the day (puts added higher) = support rising; calls added lower = the ceiling coming down."]);
    }
    const tc = c.filter(fin).reduce((x, y) => x + y, 0), tp = p.filter(fin).reduce((x, y) => x + Math.abs(y), 0);
    const cw = kNum(ks[ci]), pw = kNum(ks[qi]);
    return R([
      `Biggest pile of calls: ${ks[ci]}${away(ks[ci])}, the call wall. Biggest pile of puts: ${ks[qi]}${away(ks[qi])}, the put wall.`,
      tc ? `Across these strikes, puts / calls = ${(tp / tc).toFixed(2)}.` : "",
    ], [
      price ? (cw === pw ? `Both piles sit at the same strike, ${ks[ci]}, ${cw > price ? "above" : cw < price ? "below" : "at"} the price (${num(price)}): it is the level option sellers defend from both sides.`
        : pw < price && price < cw ? `The price (${num(price)}) sits between the walls. Sellers of those calls want it to stay below ${ks[ci]}, sellers of those puts want it above ${ks[qi]}, and their hedging tends to slow moves into either level.`
          : price >= cw ? "The price is at or above the call wall: the sellers of those calls are losing and may have to buy to hedge, which can push the price further." : "The price is at or below the put wall: the sellers of those puts are losing and may have to sell to hedge, which can push the price further.") : "",
      live ? "Live: only the strikes the feed carries are shown, so a wall further away appears in the end-of-day chart below." : "Walls are tendencies, not guarantees: they move as positions change during the expiry.",
    ], [
      "A close beyond a wall often changes the picture: the losing sellers hedge in the direction of the move.",
      "The 'Today's change' view shows where positions are being added: new walls forming.",
    ]);
  }
  E.oi = (o, ctx) => oiRead(o, ctx, false);
  E.liveOiLvl = (o, ctx) => oiRead(o, ctx, true);
  E.liveOi = (o, ctx) => oiRead(o, ctx, true);
  E.mcxOi = (o, ctx) => oiRead(o, ctx, true);

  E.gprof = (o) => {
    const s = (o.series || [])[0];
    if (!s) return R();
    const pp = s.data.map((d) => [xv(d), yv(d)]).filter((d) => fin(d[0]) && fin(d[1])).sort((x, y) => x[0] - y[0]);
    const ml = ((s.markLine && s.markLine.data) || []).map((d) => d.xAxis).filter((v) => fin(+v) && +v > 0).map(Number);
    const price = ml[0], flip = ml[1];
    const g = fin(price) ? interp(pp, price) : null;
    if (!fin(g)) return R();
    return R([
      `At today's price (${num(price)}), hedgers' net gamma is ${g >= 0 ? "positive" : "negative"}: ${num(g)} ₹ crore of hedging per 1% move.`,
      fin(flip) ? `It flips sign at about ${num(flip)} (${spct(flip / price - 1)} from the price).` : "No flip within ±5% of the price.",
    ], [
      g >= 0 ? "Positive gamma: as the price rises, hedgers sell; as it falls, they buy. That leans against moves, so expect steadier, more range-bound days around this price."
        : "Negative gamma: hedgers must buy as the price rises and sell as it falls. That adds to moves, so days can turn sharp quickly.",
    ], [
      fin(flip) ? `A move through ${num(flip)} would switch the regime: from calming to amplifying moves, or the other way.` : "",
    ]);
  };
  E.gmap = (o) => {
    const ks = ycat(o), c = series(o, 0), p = series(o, 1);
    if (!ks || !c) return R();
    let m = -1; ks.forEach((_, i) => { const t = Math.abs(c[i] || 0) + Math.abs((p || [])[i] || 0); if (m < 0 || t > Math.abs(c[m] || 0) + Math.abs((p || [])[m] || 0)) m = i; });
    return m >= 0 ? R([`The most hedging sits at strike ${ks[m]}.`],
      ["Gamma is heaviest where the most options sit close to the price. Near such a strike, hedging is heavy and the price often slows or pins there as expiry approaches."],
      ["If the price runs away from the heavy strikes, hedging thins out and moves can travel further."]) : R();
  };
  E.liveGamma = E.gmap;
  E.ghist = (o) => {
    const xs = xcat(o), [a, b] = window_(o), v = series(o, "Hedgers' net");
    const s = stats(v, a, b);
    if (!s) {
      const t = stats(series(o, 0), a, b);
      return t ? R([`Total gamma ${num(t.last)} ₹ crore per 1% on ${day(xs[t.li])}: ${level(t.rank)} for the period shown.`], ["More total gamma = more option hedging around the price, which usually dampens moves."], []) : R();
    }
    let run = 0; for (let i = s.li; i >= a && fin(v[i]) && (v[i] >= 0) === (s.last >= 0); i--) run++;
    const neg = s.w.filter((x) => x < 0).length / s.n;
    return R([`Hedgers are net ${s.last >= 0 ? "long" : "short"} gamma (${num(s.last)} ₹ crore per 1%) on ${day(xs[s.li])}, for the last ${run} session${run === 1 ? "" : "s"} in a row. They were short gamma on ${Math.round(neg * 100)}% of the days shown.`],
      [s.last >= 0 ? "Long gamma: their hedging calms moves." : "Short gamma: their hedging adds to moves.", "Long stretches of short gamma come with bigger daily swings."],
      ["A switch from long to short gamma: the market's shock absorber turns into an accelerator."]);
  };

  E.pcr = (o) => {
    const xs = xcat(o), [a, b] = window_(o), d = stats(series(o, "PCR daily"), a, b), avg = series(o, "10-day average");
    if (!d) return R();
    const m = avg ? avg[d.li] : null;
    return R([`Put-call ratio ${d.last.toFixed(2)} on ${day(xs[d.li])}${fin(m) ? ` against a 10-day average of ${m.toFixed(2)}` : ""}: ${level(d.rank)} for the period shown.`],
      [fin(m) ? (d.last < m ? "Fewer puts relative to calls than lately." : "More puts relative to calls than lately.") : "",
        "In India most open puts are written (sold) by traders who expect support, so a high ratio usually means confidence in a floor, not fear. Read it as crowding: very high or very low readings often come near turns."],
      [`Above ${d.q90.toFixed(2)} or below ${d.q10.toFixed(2)} would be an extreme for this period.`]);
  };
  E.toi = (o) => {
    const [a, b] = window_(o), s = stats(series(o, 0), a, b);
    return s ? R([`Total options open interest is ${spct(s.last / s.first - 1, 0)} over the period shown: ${level(s.rank)} for it.`],
      ["Rising open interest = new money opening positions; falling = positions being closed. It drops sharply after each expiry as contracts settle."], []) : R();
  };

  E.carry = (o) => {
    const xs = xcat(o), [a, b] = window_(o), s = stats(series(o, 0), a, b);
    if (!s) return R();
    const ml = (((o.series || [])[0] || {}).markLine || {}).data || [];
    const ref = ml[0] && fin(+ml[0].yAxis) ? +ml[0].yAxis : null;
    return R([`The futures premium is ${pct(s.last)} a year on ${day(xs[s.li])}${fin(ref) ? `, against the dashed reference at ${pct(ref)}` : ""}: ${level(s.rank)} for the period shown.`],
      ["Futures normally trade above spot by about the interest cost of holding the index (the cost of carry).",
        s.last < 0 ? "A discount (futures below spot) shows selling or hedging pressure." : fin(ref) && s.last > ref * 1.3 ? "Well above the reference: buyers are paying up for leveraged long exposure." : fin(ref) && s.last < ref * 0.6 ? "Well below the reference: little appetite for long futures, or heavy hedging." : "Close to a normal cost of carry: nothing unusual in futures pricing."],
      ["A premium that collapses while the price rises = the rally is not backed by futures buyers."]);
  };
  E.calc = (o) => {
    const [a, b] = window_(o), r = stats(series(o, "Roll rate"), a, b);
    return r ? R([`Rolling into next month costs ${pct(r.last)} a year: ${level(r.rank)} for the period shown.`],
      ["A dear roll means traders are keen to keep long positions into next month; a cheap one, that they are not."], []) : R();
  };
  E.foi = (o) => {
    const [a, b] = window_(o), v = series(o, 0), s = stats(v, a, b);
    if (!s) return R();
    const k5 = back(v, s.li, 5);
    return R([`Futures open interest ${num(s.last)}${fin(k5) ? `, ${spct(s.last / k5 - 1, 1)} over 5 sessions` : ""}: ${level(s.rank)} for the period shown.`],
      ["Read it with the price. Price up with OI up = long build-up (new buyers). Price down with OI up = short build-up (new sellers). Price up with OI down = short covering. Price down with OI down = long unwinding."],
      ["The Futures tab's 30-session table labels each day this way."]);
  };
  E.roll = (o) => {
    const xs = xcat(o), v = series(o, 0), s = stats(v, 0, (v || []).length - 1);
    if (!s) return R();
    const avg = s.w.reduce((x, y) => x + y, 0) / s.n;
    return R([`Before the ${day(xs[s.li])} expiry, ${pct(s.last, 0)} of positions had moved to the next month, against an average of ${pct(avg, 0)} across the expiries shown.`],
      [s.last > avg ? "Higher than usual: traders are keeping their bets on into next month." : "Lower than usual: traders closed rather than carried their positions."], []);
  };

  function groups(o, fmt) {
    const [a, b] = window_(o);
    return (o.series || []).filter((s) => s.name).map((s) => {
      const v = series(o, s.name), st = stats(v, a, b);
      if (!st) return "";
      const k5 = back(v, st.li, 5);
      return `${s.name}: ${fmt(st.last)}, ${level(st.rank)} for the period shown${fin(k5) ? ` (5 sessions ago ${fmt(k5)})` : ""}.`;
    }).filter(Boolean);
  }
  E.ls = (o) => {
    const [a, b] = window_(o), fii = stats(series(o, "FII"), a, b);
    return R(groups(o, (v) => pct(v, 0) + " long"), [
      fii ? `FIIs hold ${pct(fii.last, 0)} of their index futures as longs, so ${pct(1 - fii.last, 0)} are short. ${fii.last < 0.3 ? "That is a heavily short book: hedged, or positioned for a fall." : fii.last > 0.6 ? "That is a heavily long book." : ""}` : "",
      "FIIs and clients usually sit on opposite sides: when one is long, the other is short. Extremes on both at once have often come before a turn, but not every time.",
    ], ["A quick rise in the FII long share from a low level = FIIs covering shorts, which often comes with a rally."]);
  };
  E.net = (o) => R(groups(o, (v) => `${v >= 0 ? "net long" : "net short"} ${num(Math.abs(v))} contracts`), ["The trend over weeks matters more than one day."], []);
  E.opt = (o) => R(groups(o, (v) => `${v >= 0 ? "net calls over puts" : "net puts over calls"} by ${num(Math.abs(v))}`),
    ["Net puts = positioned for a fall, or hedged; net calls = positioned for a rise."], []);

  E.fd = (o) => {
    const xs = xcat(o), [a, b] = window_(o), f = series(o, "FII"), d = series(o, "DII"), sf = stats(f, a, b), sd = stats(d, a, b);
    if (!sf) return R();
    const sum = (s) => s.w.reduce((x, y) => x + y, 0);
    let run = 0; for (let i = sf.li; i >= a && fin(f[i]) && (f[i] >= 0) === (sf.last >= 0); i--) run++;
    const cr = (v) => `₹${num(Math.abs(v))} cr`;
    return R([
      `On ${day(xs[sf.li])}, FIIs ${sf.last >= 0 ? "bought" : "sold"} ${cr(sf.last)}${sd ? ` and DIIs ${sd.last >= 0 ? "bought" : "sold"} ${cr(sd.last)}` : ""}.`,
      `Over the period shown (${period(o)}), FIIs net ${sum(sf) >= 0 ? "bought" : "sold"} ${cr(sum(sf))}${sd ? ` and DIIs net ${sum(sd) >= 0 ? "bought" : "sold"} ${cr(sum(sd))}` : ""}.`,
      `FIIs have ${sf.last >= 0 ? "bought" : "sold"} on the last ${run} session${run === 1 ? "" : "s"} in a row.`,
    ], [
      "Foreign money moves the market and the rupee: sustained FII buying usually supports both, sustained selling weighs on both.",
      "DIIs (Indian mutual funds and insurers, fed by SIPs) often buy when FIIs sell, cushioning the fall.",
    ], ["One day says little. A long run of buying or selling, or a single day several times the usual size, says a lot."]);
  };
  E.fc = (o) => {
    const [a, b] = window_(o), f = stats(series(o, "FII"), a, b), d = stats(series(o, "DII"), a, b);
    return f ? R([`Since the start of this chart, FIIs have net ${f.last >= 0 ? "bought" : "sold"} ₹${num(Math.abs(f.last))} cr${d ? `; DIIs net ${d.last >= 0 ? "bought" : "sold"} ₹${num(Math.abs(d.last))} cr` : ""}.`],
      ["A line sloping up = steady buying; down = steady selling. The slope matters more than the level."], []) : R();
  };

  E.macro = (o) => {
    const ks = ycat(o), v = series(o, 0);
    if (!ks || !v) return R();
    const p = ks.map((k, i) => [k, v[i]]).filter((x) => fin(x[1])).sort((x, y) => y[1] - x[1]);
    if (!p.length) return R();
    const near = p.filter((x) => x[1] < 1.2).map((x) => x[0]);
    return R([`It moves most on: ${p.slice(0, 3).map((x) => `${x[0]} (${x[1].toFixed(1)}× a normal day)`).join(", ")}.`,
      near.length ? `${near.join(", ")} move it about as much as an ordinary day (under 1.2×).` : ""],
      ["The dashed line at 1× is an ordinary day. A bar of 2× means that event's day typically moves twice as much.",
        "Scheduled events (RBI, Fed, data) are usually priced in beforehand, so they rarely move much more than normal; unscheduled shocks (oil, geopolitics) are not, so they move more."],
      ["Check the Calendar for the next of these events, and the table below for how often the move beat what options priced."]);
  };

  E.map = (o) => {
    const dots = [];
    (o.series || []).filter((s) => s.type === "scatter").forEach((s) => (s.data || []).forEach((d) => { const v = d.value || d; if (fin(v[0]) && fin(v[1])) dots.push({ n: d.name, x: v[0], y: v[1] }); }));
    if (!dots.length) return R();
    const dear = dots.filter((d) => d.x > 0.8).sort((a, b) => b.x - a.x), cheap = dots.filter((d) => d.x < 0.2).sort((a, b) => a.x - b.x);
    const n = dots.find((d) => d.n === "NIFTY");
    const share = dots.filter((d) => d.x > 0.5).length / dots.length;
    return R([
      n ? `NIFTY's options are at the ${ord(n.x)} percentile of their year: ${level(n.x)}.` : "",
      dear.length ? `Dearest against their own history: ${dear.slice(0, 4).map((d) => d.n).join(", ")}.` : "No instrument's options are at a yearly extreme on the dear side.",
      cheap.length ? `Cheapest: ${cheap.slice(0, 4).map((d) => d.n).join(", ")}.` : "",
      `${dots.filter((d) => d.x > 0.5).length} of ${dots.length} instruments have options dearer than the middle of their year.`,
    ], [
      share > 0.7 ? "Most instruments are dear at once: the whole market is nervous, a macro worry rather than single-stock news." : share < 0.3 ? "Most instruments are cheap at once: a calm, complacent market." : "A mixed picture: nervousness is concentrated in particular names.",
      "A single dot far to the right usually has its own news ahead, such as results.",
    ], ["Open the dots furthest from the middle: those are the unusual ones today."]);
  };

  E.bvol = (o) => {
    const [a, b] = window_(o), d = stats(series(o, "Dear"), a, b), c = stats(series(o, "Cheap"), a, b);
    return d && c ? R([`${pct(d.last, 0)} of F&O stocks have unusually dear options and ${pct(c.last, 0)} unusually cheap ones.`],
      [d.last > 0.25 ? "Many stocks are dear at once: a market-wide worry, not stock news." : "Few stocks are dear at once: any nervousness is stock-specific."],
      ["A jump in the dear share across many stocks together is an early sign of market-wide stress."]) : R();
  };
  E.bpos = (o) => {
    const [a, b] = window_(o);
    const p = (o.series || []).map((s) => [s.name, stats(series(o, s.name), a, b)]).filter((x) => x[1]);
    if (!p.length) return R();
    p.sort((x, y) => y[1].last - x[1].last);
    return R([`Today the most common futures read across F&O stocks is ${p[0][0].toLowerCase()} (${pct(p[0][1].last, 0)} of stocks). Shares: ${p.map((x) => `${x[0].toLowerCase()} ${pct(x[1].last, 0)}`).join(", ")}.`],
      ["Build-ups are new positions opening; covering and unwinding are positions closing. Long build-up leading = fresh buying; short build-up leading = fresh selling."], []);
  };
  const disp = (o) => {
    const [a, b] = window_(o), i = stats(series(o, "Implied"), a, b), r = stats(series(o, "Realised"), a, b);
    return i && r ? R([`Options price the index's stocks to move together at ${i.last.toFixed(2)} (implied correlation), against ${r.last.toFixed(2)} actually realised. Implied correlation is ${level(i.rank)} for the period shown.`],
      [i.last > r.last ? "Implied above realised: index options are dear against their stocks, the usual state." : "Implied below realised: stocks are moving together more than options price, which often happens in a sell-off.",
        "High correlation = stocks moving as one block, usually fear. Low = a stock-picker's market, where each name follows its own news."], []) : R();
  };

  E.spark = (o) => {
    const xs = xcat(o), v = series(o, 0), s = stats(v, ...window_(o));
    return s ? R([`From ${day(xs[s.fi])} to ${day(xs[s.li])} the price moved ${spct(s.last / s.first - 1)}, from ${num(s.first, 1)} to ${num(s.last, 1)}.`,
      `It is ${spct(s.last / s.hi - 1)} from the period's high (${num(s.hi, 1)} on ${day(xs[s.hiI])}) and ${spct(s.last / s.lo - 1)} from its low.`],
      [s.last / s.hi > 0.97 ? "Trading close to the top of its range." : s.last / s.lo < 1.03 ? "Trading close to the bottom of its range." : "Trading inside its range."], []) : R();
  };

  E.mcxh = (o) => {                                // MCX daily history (private, from Fyers)
    const r = E.spark(o);
    if (!r.now.length) return r;
    const xs = xcat(o), [a, b] = window_(o), v = series(o, 0);
    const lr = []; for (let i = Math.max(a + 1, b - 20); i <= b; i++) if (fin(v[i]) && fin(v[i - 1])) lr.push(Math.log(v[i] / v[i - 1]));
    const m = lr.reduce((x, y) => x + y, 0) / (lr.length || 1);
    const rv = lr.length > 9 ? Math.sqrt(lr.reduce((x, y) => x + (y - m) ** 2, 0) / (lr.length - 1) * 252) : null;
    if (fin(rv)) r.now.push(`Over the last 21 sessions shown it moved like ${pct(rv)} a year: a typical day of about ${(rv / 16 * 100).toFixed(2)}%.`);
    r.means.push("A continuous future joins each expiring contract to the next, so a small step can appear at a roll; the trend and the size of moves are what to read.");
    r.watch.push("Compare the realised move here with what the live options price (the live panel above): options well above recent movement are dear.");
    return R(r.now, r.means, r.watch);
  };

  E.nwk = (o) => {                                 // a news situation: stories a week over the past year
    const xs = xcat(o) || [], v = (series(o, 0) || []).map((x) => (fin(x) ? x : 0));
    if (!v.length) return R(["No stories about this situation in the past year."], [], []);
    const total = v.reduce((a, x) => a + x, 0);
    if (!total) return R(["No stories about this situation in the past year."], ["It is quiet: nothing in the feed matched it."], []);
    const sorted = [...v].sort((a, b) => a - b), med = sorted[Math.floor(sorted.length / 2)];
    let pk = 0; v.forEach((x, i) => { if (x > v[pk]) pk = i; });
    const last = v[v.length - 1], prev = v.length > 1 ? v[v.length - 2] : null, quietWeeks = v.filter((x) => !x).length;
    return R([
      `The latest week (from ${day(xs[xs.length - 1])}) has ${num(last)} stor${last === 1 ? "y" : "ies"}${prev !== null ? `, against ${num(prev)} the week before` : ""}; a typical week this year had ${num(med)}.`,
      `The busiest week was from ${day(xs[pk])}, with ${num(v[pk])}. ${quietWeeks ? `${quietWeeks} of ${v.length} weeks had none.` : "Every week had some coverage."}`,
    ], [
      last > Math.max(2 * med, med + 3) ? "Coverage is well above its usual level: the situation is live now, and markets tend to be more sensitive to it." :
        last === 0 && med > 0 ? "Coverage has gone quiet compared with its year: the situation is in the background for now." :
        "Coverage is around its usual level for the year.",
      "The latest bar may be a week still in progress, so it can grow before the week ends.",
    ], ["A sudden jump in weekly stories, especially with the Live headlines badge lit, is the early sign the situation is moving again."]);
  };

  E.payoff = (o) => {                              // the Strategy lab's payoff chart
    const xs = (xcat(o) || []).map(Number), ex = series(o, "At expiry"), td = series(o, "Today");
    if (!ex || !ex.length) return R();
    let hi = 0, lo = 0; ex.forEach((v, i) => { if (v > ex[hi]) hi = i; if (v < ex[lo]) lo = i; });
    const ml = (((o.series || [])[0] || {}).markLine || {}).data || [];
    const fi = ml.map((d) => d && d.xAxis).find((v) => Number.isInteger(v));
    const mid = Number.isInteger(fi) ? fi : Math.floor(xs.length / 2), be = [];
    for (let i = 1; i < ex.length; i++) if ((ex[i - 1] < 0) !== (ex[i] < 0)) be.push(xs[i]);
    const endsUp = ex[ex.length - 1] > ex[ex.length - 2] + 1e-6, endsDn = ex[0] > ex[1] + 1e-6;
    return R([
      `At expiry this structure makes the most, about ₹${num(ex[hi])}, near ${num(xs[hi])}, and loses the most, about ₹${num(-ex[lo])}, near ${num(xs[lo])} (within the range drawn).`,
      be.length ? `It breaks even near ${be.map((b) => num(b)).join(" and ")}.` : "It does not cross zero in the range drawn.",
      td && fin(td[hi]) ? `Valued today (dashed) it would show ₹${num(td[hi])} at that best price: the gap to the expiry line is time value still in the options, which runs off as expiry nears.` : "",
    ], [
      ex[mid] > ex[0] && ex[mid] > ex[ex.length - 1] ? "It profits when the price stays near the middle: a bet that the market moves less than the options price in." :
        ex[mid] < ex[0] && ex[mid] < ex[ex.length - 1] ? "It profits when the price moves far either way: a bet that the market moves more than the options price in." :
        ex[ex.length - 1] > ex[0] ? "It profits as the price rises: a directional view up." : "It profits as the price falls: a directional view down.",
      endsUp || endsDn ? "One end keeps rising in the drawn range: the gain there is open-ended." : "",
      ex[lo] < 0 && (ex[0] === ex[lo] || ex[ex.length - 1] === ex[lo]) ? "Its worst case is at an edge of the range: if a sold option is uncovered the loss keeps growing past it." : "",
    ], ["Theta and vega in the tiles above: they say what one day and one vol point do before expiry.",
      "These are model prices from the close; a real fill pays the spread, and costs come on top."]);
  };

  // positioning through the day (live-ui.js drawPos): the relay's rows, a minute each
  const firstLast = (v) => { const i = v.findIndex(fin), j = v.length - 1 - [...v].reverse().findIndex(fin); return i < 0 ? null : { a: v[i], b: v[j], i, j }; };
  const bigN = (x) => { const a = Math.abs(x); return a >= 1e7 ? (x / 1e7).toFixed(2) + " cr" : a >= 1e5 ? (x / 1e5).toFixed(2) + " L" : num(x); };
  E.livePosOi = (o) => {
    const xs = xcat(o) || [], c = firstLast(series(o, "Call OI") || []), p = firstLast(series(o, "Put OI") || []), r = firstLast(series(o, "Put/call ratio") || []);
    if (!c || !p) return R();
    const dc = c.b - c.a, dp = p.b - p.a;
    return R([
      `Since ${xs[c.i]}, call open interest ${dc >= 0 ? "rose" : "fell"} by ${bigN(Math.abs(dc))} to ${bigN(c.b)}, and put open interest ${dp >= 0 ? "rose" : "fell"} by ${bigN(Math.abs(dp))} to ${bigN(p.b)} (at ${xs[c.j]}).`,
      r ? `The put/call ratio went from ${r.a.toFixed(2)} to ${r.b.toFixed(2)}.` : "",
    ], [
      dp > 0 && dp > Math.abs(dc) ? "Puts are being added faster than calls: in India that is mostly put writing, sellers betting the price holds above their strikes." :
        dc > 0 && dc > Math.abs(dp) ? "Calls are being added faster than puts: mostly call writing, sellers betting the price stays below their strikes." :
        dc < 0 && dp < 0 ? "Both sides are shrinking: positions are being closed, often before an expiry or after a move." : "Calls and puts are changing about evenly.",
      "Open interest says how many contracts are open, not who is long: read it with the walls and the price, not as a direction call.",
    ], ["A put/call ratio crossing 1 during the day, or one side jumping in a few minutes, is worth a look at the walls below."]);
  };
  E.livePosLvl = (o) => {
    const xs = xcat(o) || [], px = firstLast(series(o, "Price") || []), cw = series(o, "Call wall") || [], pw = series(o, "Put wall") || [], mp = firstLast(series(o, "Max pain") || []);
    if (!px) return R();
    const moves = (v) => { let n = 0, last = null; v.forEach((x) => { if (fin(x)) { if (last !== null && x !== last) n += 1; last = x; } }); return { n, last }; };
    const c = moves(cw), q = moves(pw);
    return R([
      `At ${xs[px.j]} the price is ${num(px.b)}${fin(c.last) ? `, the call wall ${num(c.last)} (${spct(c.last / px.b - 1, 1)} away)` : ""}${fin(q.last) ? ` and the put wall ${num(q.last)} (${spct(q.last / px.b - 1, 1)})` : ""}.`,
      `Today the call wall moved ${c.n} time${c.n === 1 ? "" : "s"} and the put wall ${q.n} time${q.n === 1 ? "" : "s"} on the chart${mp ? `; max pain is ${num(mp.b)}` : ""}.`,
    ], [
      "The walls are the strikes with the most open calls above the price and the most open puts below it: where option sellers have the most at stake. A wall that moves with the price shows sellers rolling their positions.",
      "Walls are often talked about as support and resistance; they are where positions sit, not a guarantee the price stops there.",
    ], ["A call wall moving up (or a put wall moving down) through the day: sellers giving room. The list under the chart gives the minute it happened."]);
  };
  E.livePosFut = (o) => {
    const xs = xcat(o) || [], fu = firstLast(series(o, "Future") || []), oi = firstLast(series(o, "Open interest") || []);
    if (!fu || !oi) return R();
    const dp = fu.b / fu.a - 1, doi = oi.b / oi.a - 1, lab = root.LiveCore ? root.LiveCore.buildup(dp, doi) : null;
    return R([
      `Since ${xs[fu.i]}, the future moved ${spct(dp, 2)} (${num(fu.a, 1)} → ${num(fu.b, 1)}) and its open interest ${spct(doi, 1)} (${bigN(oi.a)} → ${bigN(oi.b)}).`,
      lab ? `Over the day so far that reads as ${lab.toLowerCase()}.` : "",
    ], [
      "Price and open interest together: new money pushing the price (build-up) or old positions being closed (covering and unwinding). The read against the last close is in the line above the chart.",
    ], ["A change in the read through the day, listed under the chart with its minute, is the moment positioning turned."]);
  };

  E.liveIntra = (o) => {
    const xs = xcat(o), st = series(o, "Straddle"), iv = series(o, "Implied vol");
    const s = stats(st, 0, (st || []).length - 1), v = stats(iv, 0, (iv || []).length - 1);
    if (!s) return R();
    return R([
      `At ${xs[s.li]} the at-the-money straddle costs ₹${num(s.last, 1)}, against ₹${num(s.first, 1)} at ${xs[s.fi]} (${spct(s.last / s.first - 1, 0)} today).`,
      v ? `Implied vol is ${pct(v.last)} now, against ${pct(v.first)} at the start of the day (high ${pct(v.hi)} at ${xs[v.hiI]}).` : "",
    ], [
      "The straddle is the market's price for the remaining movement until expiry. It falls through the day from time decay alone; it rises when traders expect more movement or the price is moving.",
      v && v.last > v.first + 0.01 ? "Implied vol has risen today: traders are paying more for movement, often on news or a sharp move." : v && v.last < v.first - 0.01 ? "Implied vol has fallen today: the market is calming." : "Implied vol is about where it started the day.",
    ], ["A sudden jump in implied vol: check the News page and the headlines for what changed."]);
  };

  // generic: any other chart, from its own series and axis
  function generic(o) {
    const xs = xcat(o), [a, b] = window_(o);
    const f = (((o.yAxis || [])[0] || {}).axisLabel || {}).formatter;
    const fmt = (v) => { try { return typeof f === "function" ? f(v) : num(v, Math.abs(v) < 10 ? 2 : 0); } catch (e) { return num(v, 2); } };
    if (!xs) return R();
    const dated = /^\d{4}-\d{2}-\d{2}$/.test(String(xs[b]));
    const out = (o.series || []).filter((s) => s.type === "line" || s.type === "bar").slice(0, 3).map((s, k) => {
      const st = stats(series(o, k), a, b);
      if (!st) return "";
      const nm = s.name || "The line";
      return dated ? `${nm}: ${fmt(st.last)} at ${day(xs[st.li])}, ${level(st.rank)} for the period shown (high ${fmt(st.hi)} on ${day(xs[st.hiI])}, low ${fmt(st.lo)} on ${day(xs[st.loI])}).`
        : `${nm}: ${fmt(st.last)} now, ${level(st.rank)} against the rest of the chart (high ${fmt(st.hi)}, low ${fmt(st.lo)}).`;
    }).filter(Boolean);
    return R(out.length && dated ? [...out, `Period: ${period(o)}.`] : out,
      out.length ? ["'Normal' means inside the middle 40% of this chart's own values for the period; 'very high' or 'very low', the top or bottom 10%."] : [], []);
  }

  // the sector vol board: many small charts, one per sector; items = [{name, values}]
  function sectors(items) {
    const r = items.map((it) => { const st = stats(it.values.map((v) => (fin(+v) ? +v : null)), 0, it.values.length - 1); return st ? { n: it.name, v: st.last, p: st.rank } : null; }).filter(Boolean);
    if (!r.length) return R();
    const byRank = [...r].sort((x, y) => y.p - x.p), byLevel = [...r].sort((x, y) => y.v - x.v);
    const hot = byRank.filter((x) => x.p > 0.8);
    return R([
      hot.length ? `${hot.length} of ${r.length} sectors are moving more than usual for their own year: ${hot.slice(0, 5).map((x) => `${x.n} (${pct(x.v, 0)})`).join(", ")}.` : "No sector is moving unusually for its own year.",
      `Calmest against their own year: ${byRank.slice(-3).reverse().map((x) => `${x.n} (${pct(x.v, 0)})`).join(", ")}.`,
      `Most volatile in absolute terms: ${byLevel.slice(0, 3).map((x) => `${x.n} (${pct(x.v, 0)} a year)`).join(", ")}.`,
    ], [hot.length > r.length / 2 ? "Most sectors are running hot together: the whole market is nervous." : "Heat is concentrated in a few sectors: their own news is driving them."],
    ["A sector 'waking' (its last week far livelier than its last quarter) often has news or rotation behind it."]);
  }

  function explain(id, o, ctx) {
    const empty = R();
    if (!o) return empty;
    let f = E[id];
    if (!f && /^disp_/.test(id)) f = disp;
    let r;
    try { r = f ? f(o, ctx || {}) : generic(o); } catch (e) { r = empty; }
    if (Array.isArray(r)) r = R(r);
    const clean = (a) => (a || []).filter((x) => x && String(x).trim());
    r = { now: clean(r.now), means: clean(r.means), watch: clean(r.watch) };
    if (!r.now.length) { try { r = generic(o); } catch (e) { r = empty; } r = { now: clean(r.now), means: clean(r.means), watch: clean(r.watch) }; }
    return r;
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
  const LIVE_ID = /^(live|mcx)/;

  function render(card) {
    const panel = card.querySelector(":scope > .explain");
    if (!panel || panel.hidden) return;
    const charts = [...card.querySelectorAll(".chart")].filter((el) => root.echarts && root.echarts.getInstanceByDom(el));
    const view = ((card.querySelector(".seg button.on") || {}).textContent || "").trim();
    const sec = charts.filter((el) => /^sec\d+$/.test(el.id));
    const parts = sec.length > 1
      ? [sectors(sec.map((el) => ({
        name: (() => { const td = ((el.closest("tr") || {}).cells || [])[0]; return td ? (td.firstChild && td.firstChild.nodeType === 3 ? td.firstChild.textContent.trim() : td.textContent.trim()) : el.id; })(),
        values: (root.echarts.getInstanceByDom(el).getOption().series[0].data || []).map(yv) })))]
      : charts.slice(0, 2).map((el) => explain(el.id, root.echarts.getInstanceByDom(el).getOption(), { view }));
    const merge = (k) => [...new Set(parts.flatMap((p) => p[k]))];
    const now = merge("now"), means = merge("means"), watch = merge("watch");
    const guide = root.ReadGuide && root.ReadGuide.find(titleOf(card));
    const list = (h, a) => (a.length ? `<h5>${h}</h5><ul>${a.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>` : "");
    const isLive = charts.some((el) => LIVE_ID.test(el.id));
    const t = new Date().toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    panel.innerHTML = (guide && guide.shows ? `<h5>What this chart shows</h5><p>${esc(guide.shows)}</p>` : "") +
      (now.length ? list("What it says now", now) + list("What it means", means) + list("What to watch", watch) : `<p>No numbers on this chart to read yet.</p>`) +
      `<p class="explain-foot">${isLive ? `Live: rewritten on every refresh in the session (last at ${t}).` : "Written from this chart's numbers as shown: change the period or zoom and it rewrites itself; the data behind it updates after each market close."} It describes; it does not forecast.</p>`;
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
      const key = titleOf(card) || el.id;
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
