"""The pre-market picture: where NIFTY should open, how big the day should be, the regime, and what is known about
direction, each with its own out-of-sample record. Built in two halves:

  * study(...)     nightly, in the MarketLens build: measures everything the morning panel quotes, on NIFTY since
                   2019, fitted before SPLIT and judged only after it (premarket_model.json)
  * snapshot(...)  each morning (marketlens/premarket.py): GIFT NIFTY and the overnight cues, read through the
                   model, into premarket.json

What the record showed when this was built (28 Nov 2026, out-of-sample 595 sessions from Jul 2024):
  * the OPENING GAP is priced overnight: US futures (corr +0.37), the CBOE VIX change (-0.41) and the dollar (-0.18)
    each explain part of it, and GIFT NIFTY, the market's own price for the open, explains more;
  * the SIZE of the day is priced by options: the actual high-low range ran 1.06x the front IV's one-day move on the
    median day (corr 0.39);
  * the DIRECTION after the open is not predicted by anything known before it: the gap, US futures, India VIX, PCR,
    IV against realised, the futures basis, the trend, FII index-futures positioning (its level, rank and changes)
    and FII options stance all scored 43-55% out-of-sample. The famous "FIIs very short -> rally" held before 2024
    (61% up over 5 sessions against 56%) and failed after (49%). The page says so, and keeps the table current.
Descriptive and honest: nothing here is a trading signal.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .narrative import ordinal
from .vol import session_move

SPLIT = pd.Timestamp("2024-07-01")
GAP_FACTORS = [("es", "S&P 500 futures overnight"), ("usvix", "CBOE VIX change (pts)"), ("dxy", "US dollar index")]
BIG_GAP = 0.0075                                  # a gap this size or more is a "big" gap for the fill statistics


def _us_bar_before(s: pd.Series, india_days: pd.DatetimeIndex, diff: bool) -> np.ndarray:
    """For each Indian session D, the change of the latest US daily bar dated before D (it closed before India opened)."""
    s = s.dropna().sort_index()
    r = (s.diff() if diff else np.log(s).diff()).values
    idx = s.index.searchsorted(india_days, side="left") - 1
    return np.array([r[i] if i >= 0 else np.nan for i in idx])


def features(nf: pd.DataFrame, panel: pd.DataFrame, glob: pd.DataFrame, poi: pd.DataFrame | None) -> pd.DataFrame:
    """One row per NIFTY session: the targets (gap, open-to-close, close-to-close, range) and every factor known
    before that session's open."""
    d = pd.DataFrame(index=nf.index)
    pc = nf["close"].shift(1)
    d["prev_close"] = pc
    d["gap"] = nf["open"] / pc - 1
    d["oc"] = nf["close"] / nf["open"] - 1
    d["cc"] = nf["close"] / pc - 1
    d["rng"] = (nf["high"] - nf["low"]) / nf["open"]
    d["filled"] = np.where(d["gap"] > 0, nf["low"] <= pc, np.where(d["gap"] < 0, nf["high"] >= pc, np.nan))
    gl = glob.pivot_table(index="date", columns="ticker", values="close", aggfunc="last").sort_index() if len(glob) else pd.DataFrame()
    for tk, nm, diff in (("ES=F", "es", False), ("^VIX", "usvix", True), ("DX-Y.NYB", "dxy", False), ("BZ=F", "brent", False), ("^TNX", "ust", True)):
        if tk in gl:
            d[nm] = _us_bar_before(gl[tk], d.index, diff)
    L = lambda s: s.reindex(d.index).shift(1)
    if panel is not None and len(panel):
        d["exp_move"] = L(session_move(panel["iv_front"]))           # one session's priced move on the trading clock
        d["ivrv"] = L(panel["iv30"] - panel["rv21"])
        d["pcr_z"] = L((panel["pcr_oi"] - panel["pcr_oi"].rolling(60).mean()) / panel["pcr_oi"].rolling(60).std())
        d["basis"] = L(panel["basis"])
    d["trend20"] = L(nf["close"] / nf["close"].rolling(20).mean() - 1)
    d["prev_cc"] = d["cc"].shift(1)
    if poi is not None and len(poi):
        f = poi[poi["participant"] == "FII"].set_index("date").sort_index()
        share = f["fut_idx_long"] / (f["fut_idx_long"] + f["fut_idx_short"])
        d["fii_share_rank"] = L(share.rolling(252, min_periods=120).rank(pct=True))
        d["fii_share_5d"] = L(share - share.shift(5))
        opt = (f["opt_idx_call_long"] - f["opt_idx_call_short"]) - (f["opt_idx_put_long"] - f["opt_idx_put_short"])
        d["fii_opt_z"] = L((opt - opt.rolling(60).mean()) / opt.rolling(60).std())
    return d


DIRECTION_FACTORS = [
    ("gap", "The opening gap itself"), ("es", "US futures overnight"), ("usvix", "CBOE VIX change"),
    ("prev_cc", "Yesterday's move"), ("trend20", "Price against its 20-day average"), ("pcr_z", "Put-call ratio (against its 60 days)"),
    ("ivrv", "Options against realised volatility"), ("basis", "Futures premium"), ("fii_share_rank", "FII index futures: long share (rank in its year)"),
    ("fii_share_5d", "FII index futures: long share, 5-day change"), ("fii_opt_z", "FII index options stance"), ("brent", "Brent crude overnight"),
]


def factor_record(d: pd.DataFrame, factor: str, target: str, split=SPLIT) -> dict | None:
    """In-sample and out-of-sample correlation, and the out-of-sample hit rate when the factor sits in its top or bottom
    third (cut points from the in-sample half), betting the in-sample sign."""
    a = d.loc[d.index < split, [factor, target]].dropna()
    b = d.loc[d.index >= split, [factor, target]].dropna()
    if len(a) < 100 or len(b) < 60:
        return None
    ci, co = float(a[factor].corr(a[target])), float(b[factor].corr(b[target]))
    lo, hi = a[factor].quantile(1 / 3), a[factor].quantile(2 / 3)
    e = b[(b[factor] <= lo) | (b[factor] >= hi)]
    sign = 1.0 if ci >= 0 else -1.0
    pred = np.where(e[factor] >= hi, sign, -sign)
    hit = float((np.sign(e[target]) == pred).mean()) if len(e) else None
    n = len(e)
    se = math.sqrt(0.25 / n) if n else None                     # a coin flip's standard error at this n
    return {"corr_in": ci, "corr_out": co, "n_out": int(n), "hit_out": hit, "coin_band": se * 1.96 if se else None,
            "works": bool(hit is not None and se and hit - 0.5 > 1.96 * se and np.sign(co) == np.sign(ci))}


def study(nf: pd.DataFrame, panel: pd.DataFrame, glob: pd.DataFrame, poi: pd.DataFrame | None, asof) -> dict:
    d = features(nf, panel, glob, poi)
    d = d[d.index <= pd.Timestamp(asof)]
    ins, oos = d[d.index < SPLIT], d[d.index >= SPLIT]
    out = {"split": str(SPLIT.date()), "n_in": int(len(ins.dropna(subset=["gap"]))), "n_out": int(len(oos.dropna(subset=["gap"])))}

    # 1. the gap from the overnight cues: least squares on the factors present, fitted in-sample, judged after
    cols = [f for f, _ in GAP_FACTORS if f in d]
    a, b = ins[cols + ["gap"]].dropna(), oos[cols + ["gap"]].dropna()
    if len(a) > 200 and len(b) > 60 and cols:
        X = np.column_stack([a[cols].values, np.ones(len(a))])
        coef = np.linalg.lstsq(X, a["gap"].values, rcond=None)[0]
        pred = np.column_stack([b[cols].values, np.ones(len(b))]) @ coef
        big = np.abs(pred) >= np.quantile(np.abs(pred), 2 / 3)
        full = d[cols + ["gap"]].dropna()
        coef_all = np.linalg.lstsq(np.column_stack([full[cols].values, np.ones(len(full))]), full["gap"].values, rcond=None)[0]
        out["gap_model"] = {"factors": cols, "labels": dict(GAP_FACTORS), "coef": [float(c) for c in coef_all[:-1]], "intercept": float(coef_all[-1]),
                            "corr_out": float(np.corrcoef(pred, b["gap"])[0, 1]), "sign_out": float((np.sign(pred) == np.sign(b["gap"])).mean()),
                            "sign_out_big": float((np.sign(pred[big]) == np.sign(b["gap"].values[big])).mean()), "n_out": int(len(b))}
    # 2. the size of the day: the range against the front IV's one-day move, over the last two years
    r = (d["rng"] / d["exp_move"]).dropna() if "exp_move" in d else pd.Series(dtype=float)
    r = r[r.index >= r.index.max() - pd.Timedelta(days=730)] if len(r) else r
    if len(r) > 100:
        rr = d.loc[r.index, ["rng", "exp_move"]]
        out["range"] = {"q10": float(r.quantile(0.1)), "q50": float(r.quantile(0.5)), "q90": float(r.quantile(0.9)),
                        "over_1_5": float((r > 1.5).mean()), "corr": float(rr["rng"].corr(rr["exp_move"])), "n": int(len(r))}
    # 3. big gaps: how often the price traded back to the prior close the same day
    g = d.dropna(subset=["gap", "filled"])
    fills = {}
    for nm, part in (("up", g[g["gap"] >= BIG_GAP]), ("down", g[g["gap"] <= -BIG_GAP])):
        if len(part) >= 20:
            o = part[part.index >= SPLIT]
            fills[nm] = {"n": int(len(part)), "filled": float(part["filled"].mean()), "n_out": int(len(o)),
                         "filled_out": float(o["filled"].mean()) if len(o) >= 10 else None}
    out["gap_fill"] = fills
    # 4. direction after the open: every factor's record
    out["direction"] = [dict(factor=f, label=lab, **rec) for f, lab in DIRECTION_FACTORS if f in d for rec in [factor_record(d, f, "oc")] if rec]
    out["direction_any_works"] = any(x["works"] for x in out["direction"])
    out["base_up"] = float((oos["oc"].dropna() > 0).mean()) if len(oos) else None
    return out


def regime(vix_rank: float | None, ivrv: float | None, high_events: int) -> dict:
    fired = []                                                  # which part of the rule made it stressed, so the label never reads as
    if vix_rank is not None and vix_rank > 0.8:                 # "fear is high" on a day only the calendar is busy (4 Dec 2026)
        fired.append(f"India VIX is high ({ordinal(vix_rank)} percentile of its year)")
    if ivrv is not None and ivrv > 0.05:
        fired.append(f"options price {ivrv * 100:.1f} vol points more than the last month moved")
    if high_events >= 2:
        fired.append(f"{high_events} high-importance events fall today")
    if fired:
        k, why = "stressed", "; ".join(fired)
        if vix_rank is not None and vix_rank <= 0.8:
            why += f"; fear itself is {'low' if vix_rank < 0.3 else 'in its usual range'} (India VIX at the {ordinal(vix_rank)} percentile)"
    elif vix_rank is not None and vix_rank < 0.3 and not high_events:
        k, why = "calm", "fear is low and no big event falls today"
    else:
        k, why = "normal", "fear is in its usual range"
    return {"kind": k, "why": why, "rule": REGIME_RULE}


REGIME_RULE = ("A fixed rule, not a fitted model: stressed when India VIX is above the 80th percentile of its past year, or "
               "the 30-day IV is more than 5 vol points above the realised vol of the last 21 sessions, or two or more "
               "high-importance events fall today; calm when India VIX is below the 30th percentile and no high-importance "
               "event falls today; normal otherwise.")


def snapshot(model: dict, ctx: dict, gift: dict | None, cues: dict, now: pd.Timestamp) -> dict:
    """The morning panel. ctx: last session's close, front IV, VIX rank, IV - realised, positioning, today's events.
    gift: {last, expiry, ts}. cues: {name: change since India's last close (log return, or points for VIX and yields)}."""
    close = ctx.get("close")
    out = {"asof": now.strftime("%Y-%m-%d %H:%M IST"), "prev_close": close, "prev_date": ctx.get("date")}
    # where it should open
    if gift and gift.get("last") and close:
        T = max((pd.Timestamp(gift["expiry"]).date() - now.date()).days, 0) / 365
        fair = close * math.exp((0.065 - 0.012) * T)
        g = gift["last"] / fair - 1
        out["gift"] = {"last": gift["last"], "ts": gift.get("ts"), "implied_gap": g, "implied_open": close * (1 + g), "carry_pts": fair - close}
    gm = model.get("gap_model")
    if gm and all(f in cues and cues[f] is not None for f in gm["factors"]):
        p = gm["intercept"] + sum(c * cues[f] for c, f in zip(gm["coef"], gm["factors"]))
        out["cue_gap"] = {"gap": p, "open": close * (1 + p) if close else None, "sign_out": gm["sign_out"], "sign_out_big": gm["sign_out_big"]}
    # how big the day should be
    em, rg = ctx.get("exp_move"), model.get("range")
    if em and rg and close:
        base = out.get("gift", {}).get("implied_open") or close
        out["range"] = {"exp_move": em, "typical_pts": base * em * rg["q50"], "big_pts": base * em * rg["q90"],
                        "small_pts": base * em * rg["q10"], "over_1_5": rg["over_1_5"]}
    # a big gap: how often it filled
    g = out.get("gift", {}).get("implied_gap")
    if g is not None and abs(g) >= BIG_GAP:
        f = model.get("gap_fill", {}).get("up" if g > 0 else "down")
        if f:
            out["fill"] = {"dir": "up" if g > 0 else "down", **f}
    out["regime"] = regime(ctx.get("vix_rank"), ctx.get("ivrv"), sum(1 for e in ctx.get("events", []) if e.get("impact") == "High"))
    out["events"] = ctx.get("events", [])
    out["context"] = ctx.get("context", [])
    out["cues"] = cues
    out["direction"] = {"any_works": model.get("direction_any_works", False), "base_up": model.get("base_up")}
    out["lines"] = lines(out)
    return out


def lines(s: dict) -> list[str]:
    """The panel's plain story, from the snapshot's own numbers."""
    L = []
    gf, cg, rg = s.get("gift"), s.get("cue_gap"), s.get("range")
    if gf:
        L.append(f"GIFT NIFTY {gf['last']:,.0f} prices an open about {gf['implied_gap'] * 100:+.2f}% from yesterday's close "
                 f"({gf['implied_open']:,.0f} against {s['prev_close']:,.0f}), after allowing {gf['carry_pts']:,.0f} points of carry.")
    if cg:
        agree = gf is not None and (np.sign(cg["gap"]) == np.sign(gf["implied_gap"]) or abs(gf["implied_gap"]) < 0.001)
        L.append(f"The overnight cues alone (US futures, CBOE VIX, the dollar) point to {cg['gap'] * 100:+.2f}%"
                 + (f"; {'in line with' if agree else 'against'} GIFT." if gf else ".")
                 + f" That model called the gap's direction right {cg['sign_out'] * 100:.0f}% of the time out of sample ({cg['sign_out_big'] * 100:.0f}% on its bigger calls).")
    if rg:
        L.append(f"Options price a typical day of about ±{rg['typical_pts'] / 2:,.0f} points (a high-low range near {rg['typical_pts']:,.0f}); "
                 f"one day in ten runs past {rg['big_pts']:,.0f}.")
    if s.get("fill"):
        f = s["fill"]
        L.append(f"After {'up' if f['dir'] == 'up' else 'down'} gaps this size, NIFTY traded back to the previous close the same day "
                 f"{f['filled'] * 100:.0f}% of the time ({f['n']} days since 2019).")
    r = s.get("regime", {})
    L.append(f"Regime: {r.get('kind', '—')} ({r.get('why', '')}).")
    if not s.get("direction", {}).get("any_works"):
        L.append("Direction after the open: nothing known before the open has predicted it out of sample (the record below). "
                 "The open is priced; the rest of the day is not.")
    return L
