/* MarketLens strategy analyser: the payoff, the Greeks and the what-ifs of an option structure, priced from the close's
   IV smile (Black-76 on the forward, LiveCore.b76, the same pricing as the rest of the app). Read-only analysis: it
   places nothing and is not a recommendation.

   A leg: {right: "CE"|"PE"|"FUT", K, lots: +n buy | -n sell, iv (for options)}; premiums come from the smile at build.
   analyse(legs, ctx) -> everything the page shows; ctx: {F, T (years), lot, ivAtm, smile: [[K, iv], ...], days}.
   Pure functions: tested in marketlens/tests/test_payoff.py. */
(function (root) {
  "use strict";
  const LC = () => root.LiveCore || (typeof require === "function" ? require("./livecore.js") : null);
  const DAY = 1 / 365;

  function smileIv(smile, K) {                      // the close's IV at a strike: linear between strikes, flat beyond
    const s = (smile || []).filter((p) => Number.isFinite(p[0]) && Number.isFinite(p[1])).sort((a, b) => a[0] - b[0]);
    if (!s.length) return null;
    if (K <= s[0][0]) return s[0][1];
    if (K >= s[s.length - 1][0]) return s[s.length - 1][1];
    for (let i = 1; i < s.length; i++) if (K <= s[i][0]) return s[i - 1][1] + (s[i][1] - s[i - 1][1]) * (K - s[i - 1][0]) / (s[i][0] - s[i - 1][0]);
    return null;
  }

  // one unit of a leg (per share or index point) at price S, time left T and a vol shift
  function legValue(l, S, T, dIv = 0) {
    if (l.right === "FUT") return S;
    const iv = Math.max(0.01, l.iv + dIv);
    if (T <= 1e-6) return Math.max(l.right === "CE" ? S - l.K : l.K - S, 0);
    return LC().b76(S, l.K, T, iv, l.right === "CE");
  }
  // the structure's P&L in rupees at price S, after `days` (calendar), with the vols shifted by dIv
  function pnl(legs, ctx, S, days = 0, dIv = 0) {
    const T = Math.max(0, ctx.T - days * DAY);
    return legs.reduce((a, l) => a + l.lots * ctx.lot * (legValue(l, S, T, dIv) - l.entry), 0);
  }

  function priced(legs, ctx) {                    // each leg's entry price from the smile (options) or the forward (futures)
    return legs.map((l) => {
      if (l.right === "FUT") return { ...l, entry: ctx.F, iv: null };
      const iv = l.iv || smileIv(ctx.smile, l.K) || ctx.ivAtm;
      return { ...l, iv, entry: LC().b76(ctx.F, l.K, ctx.T, iv, l.right === "CE") };
    });
  }

  const ncdf = (x) => { const t = 1 / (1 + 0.3275911 * Math.abs(x) / Math.SQRT2);
    const y = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-x * x / 2);
    return x >= 0 ? 0.5 * (1 + y) : 0.5 * (1 - y); };

  function analyse(rawLegs, ctx) {
    const legs = priced(rawLegs.filter((l) => l && l.lots), ctx);
    if (!legs.length) return null;
    const F = ctx.F, sd = ctx.ivAtm * Math.sqrt(ctx.T) || 0.02;
    const lo = F * Math.exp(-4 * sd), hi = F * Math.exp(4 * sd), N = 241;
    const grid = Array.from({ length: N }, (_, i) => lo + (hi - lo) * i / (N - 1));
    const atExp = grid.map((S) => pnl(legs, ctx, S, ctx.T / DAY));
    const now = grid.map((S) => pnl(legs, ctx, S, 0));
    const mid = ctx.days ? grid.map((S) => pnl(legs, ctx, S, Math.min(ctx.days, ctx.T / DAY))) : null;
    // net premium: what opening costs (+ paid, - received), in rupees
    const net = legs.filter((l) => l.right !== "FUT").reduce((a, l) => a + l.lots * ctx.lot * l.entry, 0);
    // break-evens at expiry: where the P&L crosses zero
    const be = [];
    for (let i = 1; i < N; i++) if ((atExp[i - 1] < 0) !== (atExp[i] < 0)) be.push(grid[i - 1] + (grid[i] - grid[i - 1]) * (-atExp[i - 1]) / (atExp[i] - atExp[i - 1]));
    // unbounded ends: the slope of the payoff beyond every strike (calls and futures on the right, puts and futures on the left)
    const slopeR = legs.reduce((a, l) => a + l.lots * ctx.lot * (l.right === "PE" ? 0 : 1), 0);
    const slopeL = legs.reduce((a, l) => a + l.lots * ctx.lot * (l.right === "CE" ? 0 : -1), 0);
    // an expiry payoff is straight lines with corners only at strikes: its extremes in range are at a strike or a grid end
    const kinks = legs.filter((l) => l.right !== "FUT" && l.K >= lo && l.K <= hi).map((l) => pnl(legs, ctx, l.K, ctx.T / DAY));
    const maxP = Math.max(...atExp, ...kinks), minP = Math.min(...atExp, ...kinks);
    // probability of profit at expiry: the market's own lognormal at the at-the-money vol (risk-neutral, not a forecast)
    let pop = 0;
    for (let i = 0; i < N - 1; i++) {
      const a = grid[i], b = grid[i + 1], m = (atExp[i] + atExp[i + 1]) / 2;
      const z = (x) => (Math.log(x / F) + 0.5 * sd * sd) / sd;
      if (m > 0) pop += ncdf(z(b)) - ncdf(z(a));
    }
    // Greeks of the whole structure, in rupees, by small bumps of the pricing
    const h = F * 0.001;
    const delta = (pnl(legs, ctx, F + h) - pnl(legs, ctx, F - h)) / (2 * h);
    const gamma = (pnl(legs, ctx, F + h) - 2 * pnl(legs, ctx, F) + pnl(legs, ctx, F - h)) / (h * h);
    const theta = ctx.T > DAY ? pnl(legs, ctx, F, 1) - pnl(legs, ctx, F, 0) : null;
    const vega = (pnl(legs, ctx, F, 0, 0.005) - pnl(legs, ctx, F, 0, -0.005));
    // the what-if grid: price moves in the market's own daily units over a few horizons, and a vol shift
    const moves = [-2, -1, -0.5, 0, 0.5, 1, 2].map((k) => ({ k, S: F * Math.exp(k * sd) }));
    const horizons = [0, Math.min(Math.round(ctx.T / DAY / 2), Math.round(ctx.T / DAY)), Math.round(ctx.T / DAY)].filter((d, i, a) => a.indexOf(d) === i);
    const table = moves.map((m) => ({ k: m.k, S: m.S, cells: horizons.map((d) => ({ days: d, pnl: pnl(legs, ctx, m.S, d), up: pnl(legs, ctx, m.S, d, 0.03), down: pnl(legs, ctx, m.S, d, -0.03) })) }));
    return { legs, net, grid, atExp, now, mid, be, maxProfit: slopeR > 0 || slopeL < 0 ? Infinity : maxP, maxLoss: slopeR < 0 || slopeL > 0 ? -Infinity : minP,
      pop, delta, gamma, theta, vega, sd, horizons, table, F };
  }

  // the presets: strikes from the forward and the market's own one-sd move to expiry, rounded to listed strikes
  function preset(name, ctx, strikes) {
    const ks = (strikes || []).slice().sort((a, b) => a - b);
    const near = (x) => ks.reduce((b, k) => (Math.abs(k - x) < Math.abs(b - x) ? k : b), ks[0]);
    const F = ctx.F, m = F * ctx.ivAtm * Math.sqrt(ctx.T), atm = near(F);
    const up = (k) => near(F + k * m), dn = (k) => near(F - k * m);
    const P = {
      long_call: [{ right: "CE", K: atm, lots: 1 }], long_put: [{ right: "PE", K: atm, lots: 1 }],
      long_straddle: [{ right: "CE", K: atm, lots: 1 }, { right: "PE", K: atm, lots: 1 }],
      short_straddle: [{ right: "CE", K: atm, lots: -1 }, { right: "PE", K: atm, lots: -1 }],
      long_strangle: [{ right: "CE", K: up(1), lots: 1 }, { right: "PE", K: dn(1), lots: 1 }],
      short_strangle: [{ right: "CE", K: up(1), lots: -1 }, { right: "PE", K: dn(1), lots: -1 }],
      bull_call_spread: [{ right: "CE", K: atm, lots: 1 }, { right: "CE", K: up(1), lots: -1 }],
      bear_put_spread: [{ right: "PE", K: atm, lots: 1 }, { right: "PE", K: dn(1), lots: -1 }],
      iron_condor: [{ right: "PE", K: dn(1.5), lots: 1 }, { right: "PE", K: dn(0.6), lots: -1 }, { right: "CE", K: up(0.6), lots: -1 }, { right: "CE", K: up(1.5), lots: 1 }],
      iron_fly: [{ right: "PE", K: dn(1), lots: 1 }, { right: "PE", K: atm, lots: -1 }, { right: "CE", K: atm, lots: -1 }, { right: "CE", K: up(1), lots: 1 }],
    };
    return P[name] || [];
  }
  const PRESETS = [["long_call", "Long call"], ["long_put", "Long put"], ["long_straddle", "Long straddle"], ["short_straddle", "Short straddle"],
    ["long_strangle", "Long strangle"], ["short_strangle", "Short strangle"], ["bull_call_spread", "Bull call spread"], ["bear_put_spread", "Bear put spread"],
    ["iron_condor", "Iron condor"], ["iron_fly", "Iron fly"]];

  const api = { analyse, preset, PRESETS, smileIv, pnl };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Payoff = api;
})(typeof window !== "undefined" ? window : globalThis);
