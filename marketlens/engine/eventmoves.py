"""Results-day scorecard: what the options priced for each covered stock's results, and what happened.

The results dates and their exact times come from the company's own filing to NSE (the "Financial Result Updates" or
"Outcome of Board Meeting" filing in the news corpus's NSE feed, 2019 on), so each announcement is placed on the
right side of the close:

  * filed before 09:15 IST, or on a day the market is shut: the move is from the last close before to the next session
  * filed in market hours (09:15-15:30): from the previous close to that day's close (the news lands mid-session)
  * filed after 15:30: from that day's close to the next session's close

Everything priced is read at that "before" close, when the results were certainly still ahead. Three readings:

  priced move  the one-day move the option curve implied for the results day: the front expiry's variance above the
               forward variance to the next expiry (vol.event_vol's arithmetic, without its "clearly inverted" filter,
               so every event gets a reading and the sample is not chosen by how big the move was priced)
  actual move  the close-to-close move over the results session
  straddle     selling the front expiry's at-the-money straddle at the "before" close and buying the same strike back
               at the "after" close: the seller's gain as a share of the premium (exchange closing prices, before
               costs and spreads)

Under a fair price the actual move beats a one-standard-deviation priced move about 32% of the time (normal curve), and
its typical (median) size is about 0.67 of the priced move. The tests on these numbers are in summary()."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

FILE = Path(__file__).resolve().parents[1] / "data" / "results_events.csv"
OPEN, CLOSE = 9.25, 15.5                      # IST, in hours
FAIR_BEAT = 2 * (1 - 0.8413447460685429)      # P(|z| > 1) under a normal curve: 0.3173
FAIR_MEDIAN = 0.6744897501960817              # median |z|
TITLES = r"(Financial Results? Updates|Integrated Filing- Financial)$"


# ---------------- dates ----------------

def from_filings(f: pd.DataFrame, symbols, gap_days: int = 25, near_days: int = 40) -> pd.DataFrame:
    """Results announcements from NSE filings (columns ts, symbol, title, summary): one per company per quarter, its
    first filing. A results filing is a "Financial Result(s) Updates" or "Integrated Filing- Financial", or an
    "Outcome of Board Meeting" that mentions results or financial statements. A bare "Outcome of Board Meeting" in a
    results-season month counts only where no results filing is within `near_days` (older filings often say only
    "Outcome of Board Meeting held on ..."); those rows are marked sure=False."""
    f = f[f["symbol"].isin(list(symbols))].copy()
    if f.empty:
        return pd.DataFrame(columns=["symbol", "ts_ist", "sure"])
    f["ist"] = pd.to_datetime(f["ts"], utc=True).dt.tz_convert("Asia/Kolkata")
    s = f["summary"].fillna("").astype(str)
    outcome = f["title"].astype(str) == "Outcome of Board Meeting"
    sure = f["title"].astype(str).str.match(TITLES) | (outcome & s.str.contains(r"result|financial statement", case=False))
    maybe = outcome & ~sure & f["ist"].dt.month.isin([1, 2, 4, 5, 7, 8, 10, 11])
    f["sure"] = sure
    rows = []
    for sym, g in f[sure | maybe].sort_values("ist").groupby("symbol"):
        st = g[g["sure"]]
        keep = [r for r in g.itertuples() if r.sure or not ((st["ist"] - r.ist).abs().dt.days <= near_days).any()]
        last = None
        for r in sorted(keep, key=lambda r: r.ist):
            if last is None or (r.ist - last).days > gap_days:
                rows.append({"symbol": sym, "ts_ist": r.ist.strftime("%Y-%m-%d %H:%M"), "sure": bool(r.sure)})
                last = r.ist
    return pd.DataFrame(rows, columns=["symbol", "ts_ist", "sure"])


def load(path: Path = FILE) -> pd.DataFrame:
    if not Path(path).exists():
        return pd.DataFrame(columns=["symbol", "ts_ist", "sure"])
    return pd.read_csv(path)


def sessions(ts_ist: str, idx: pd.DatetimeIndex) -> tuple[pd.Timestamp, pd.Timestamp, str] | None:
    """(before close, after close, timing) for an announcement at ts_ist (IST, "YYYY-MM-DD HH:MM") on the trading
    days idx. None when the history does not cover both sides."""
    t = pd.Timestamp(ts_ist)
    day, h = t.normalize(), t.hour + t.minute / 60
    trading = day in idx
    if trading and OPEN <= h < CLOSE:
        timing, i_after = "in market hours", idx.get_loc(day)
        i_before = i_after - 1
    elif trading and h >= CLOSE:
        timing, i_before = "after the close", idx.get_loc(day)
        i_after = i_before + 1
    else:
        timing = "before the open" if trading else "on a closed day"
        i_after = idx.searchsorted(day)          # that day if trading (before the open), else the next session
        i_before = i_after - 1
    if i_before < 0 or i_after >= len(idx):
        return None
    return idx[i_before], idx[i_after], timing


# ---------------- what was priced ----------------

def priced_move(t: pd.DataFrame, before, after) -> dict | None:
    """The one-day move priced for the results session at the `before` close, from the front expiry that is still
    alive on the `after` day and the next expiry. Without a second expiry, or where the forward variance is not
    positive, the front's own daily vol stands in (marked separable=False)."""
    g = t[(t["date"] == before) & (t["expiry"] >= after) & (t["days"] >= 1)].dropna(subset=["atm_iv"]).sort_values("days")
    if g.empty:
        return None
    a = g.iloc[0]
    t1 = a["days"] / 365
    w1 = a["atm_iv"] ** 2 * t1
    out = {"front_expiry": str(pd.Timestamp(a["expiry"]).date()), "front_days": int(a["days"]), "front_iv": float(a["atm_iv"])}
    if len(g) >= 2:
        b = g.iloc[1]
        t2 = b["days"] / 365
        fwd = (b["atm_iv"] ** 2 * t2 - w1) / (t2 - t1) if t2 > t1 else -1
        if fwd > 0:
            ev = w1 - fwd * (t1 - 1 / 365)
            if ev > fwd / 365:                       # at least a normal day's variance on the results day
                return {**out, "move": float(np.sqrt(ev)), "normal_day": float(np.sqrt(fwd / 365)), "separable": True}
    day = float(a["atm_iv"] / np.sqrt(252))         # a trading day's share of the year's variance (calendar vol)
    return {**out, "move": day, "normal_day": day, "separable": False}


def _leg(o: pd.DataFrame, d, expiry, strike, kind):
    r = o[(o["date"] == d) & (o["expiry"] == expiry) & (o["strike"] == strike) & (o["kind"] == kind)]
    if r.empty:
        return None, False
    r = r.iloc[0]
    traded = bool(r.get("contracts", 0) and r["contracts"] > 0 and r["close"] > 0)
    px = r["close"] if traded else r.get("settle", np.nan)
    return (float(px) if px and np.isfinite(px) and px > 0 else None), traded


def straddle_trade(opt: pd.DataFrame, t: pd.DataFrame, before, after, expiry) -> dict | None:
    """Sell the at-the-money straddle of `expiry` at the before close, buy the same strike back at the after close."""
    row = t[(t["date"] == before) & (t["expiry"] == pd.Timestamp(expiry))]
    if row.empty or not np.isfinite(row["atm_strike"].iat[0]):
        return None
    k = float(row["atm_strike"].iat[0])
    o = opt[(opt["expiry"] == pd.Timestamp(expiry)) & (opt["strike"] == k) & opt["date"].isin([before, after])]
    c0, tc0 = _leg(o, before, pd.Timestamp(expiry), k, "CE")
    p0, tp0 = _leg(o, before, pd.Timestamp(expiry), k, "PE")
    c1, tc1 = _leg(o, after, pd.Timestamp(expiry), k, "CE")
    p1, tp1 = _leg(o, after, pd.Timestamp(expiry), k, "PE")
    if None in (c0, p0, c1, p1):
        return None
    s0, s1 = c0 + p0, c1 + p1
    return {"strike": k, "sold": round(s0, 2), "bought": round(s1, 2), "seller": float(1 - s1 / s0),
            "all_traded": bool(tc0 and tp0 and tc1 and tp1)}


def same_contract_iv_change(t: pd.DataFrame, before, after) -> float | None:
    """The fall (or rise) in at-the-money IV over the results session, on ONE contract: the nearest expiry with at
    least a day left after the session. Reading "the front month" on each day would compare two contracts whenever the
    front expires in between (a 30-point fake crush on a monthly that expires the day after)."""
    g1 = t[(t["date"] == after) & (t["days"] >= 1)].dropna(subset=["atm_iv"]).sort_values("days")
    for r in g1.itertuples():
        g0 = t[(t["date"] == before) & (t["expiry"] == r.expiry)].dropna(subset=["atm_iv"])
        if len(g0):
            return float(r.atm_iv - g0["atm_iv"].iat[0])
    return None


# ---------------- the study ----------------

def study(events: pd.DataFrame, close: pd.Series, t: pd.DataFrame, opt: pd.DataFrame, asof, actions=()) -> list[dict]:
    """One row per results announcement of this stock that the price and options history cover. `actions`: dates
    of splits, bonuses and demergers; an event whose window holds one is left out (the price jump is not the news)."""
    close = close.dropna()
    idx = close.index
    acts = {pd.Timestamp(a) for a in actions}
    out = []
    for e in events.itertuples():
        w = sessions(e.ts_ist, idx)
        if w is None:
            continue
        before, after, timing = w
        if after > pd.Timestamp(asof) or any(before < a <= after for a in acts):
            continue
        move = float(np.log(close[after] / close[before]))
        p = priced_move(t, before, after)
        row = {"ts": e.ts_ist, "timing": timing, "before": str(before.date()), "after": str(after.date()),
               "sure": bool(e.sure), "move": move}
        if p:
            row.update({"priced": p["move"], "normal_day": p["normal_day"], "separable": p["separable"],
                        "front_expiry": p["front_expiry"], "ratio": abs(move) / p["move"] if p["move"] > 0 else None})
            tr = straddle_trade(opt, t, before, after, p["front_expiry"])
            if tr:
                row.update({"seller": tr["seller"], "straddle_sold": tr["sold"], "straddle_bought": tr["bought"],
                            "all_traded": tr["all_traded"]})
        ivc = same_contract_iv_change(t, before, after)
        if ivc is not None:
            row["iv_change"] = ivc
        out.append(row)
    return out


def _binom_two_sided(k: int, n: int, p: float) -> float:
    """Exact two-sided binomial p-value (sum of the outcomes no more likely than k)."""
    if n == 0:
        return 1.0
    pk = [math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(n + 1)]
    return float(min(1.0, sum(x for x in pk if x <= pk[k] * (1 + 1e-9))))


def summary(rows: list[dict], boot: int = 2000, seed: int = 0) -> dict:
    """The scorecard's numbers over a set of events (one stock, or all pooled):
      beat      share of events whose actual move was bigger than the priced one; fair ≈ 32% (two-sided binomial test)
      ratio     median actual / priced; fair ≈ 0.67
      seller    the straddle seller's median and mean gain, share of wins, worst loss; the mean's 90% interval by
                bootstrap over events
      clear_*   the same test on the events whose results day stood out on the option curve (separable)
      iv_change median change in at-the-money IV over the results session, one contract (the "crush")."""
    r = [x for x in rows if x.get("ratio") is not None]
    n = len(r)
    out = {"n_events": len(rows), "n_priced": n}
    if n:
        k = sum(1 for x in r if x["ratio"] > 1)
        out.update({"beat": k / n, "beat_fair": FAIR_BEAT, "beat_p": _binom_two_sided(k, n, FAIR_BEAT),
                    "ratio_median": float(np.median([x["ratio"] for x in r])), "ratio_fair": FAIR_MEDIAN,
                    "move_median": float(np.median([abs(x["move"]) for x in r])),
                    "priced_median": float(np.median([x["priced"] for x in r]))})
    s = np.array([x["seller"] for x in rows if x.get("seller") is not None and np.isfinite(x["seller"])])
    if len(s):
        rng = np.random.default_rng(seed)
        means = rng.choice(s, size=(boot, len(s)), replace=True).mean(axis=1) if len(s) > 1 else np.array([s.mean()])
        out.update({"n_trades": int(len(s)), "seller_median": float(np.median(s)), "seller_mean": float(s.mean()),
                    "seller_win": float((s > 0).mean()), "seller_worst": float(s.min()),
                    "seller_mean_lo": float(np.quantile(means, 0.05)), "seller_mean_hi": float(np.quantile(means, 0.95))})
    c = [x for x in r if x.get("separable")]
    if c:                                           # the results day stood out clearly on the option curve
        kc = sum(1 for x in c if x["ratio"] > 1)
        out.update({"clear_n": len(c), "clear_beat": kc / len(c), "clear_beat_p": _binom_two_sided(kc, len(c), FAIR_BEAT),
                    "clear_ratio_median": float(np.median([x["ratio"] for x in c]))})
    iv = [x["iv_change"] for x in rows if x.get("iv_change") is not None]
    if iv:
        out["iv_change_median"] = float(np.median(iv))
    return out
