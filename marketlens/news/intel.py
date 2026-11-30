"""News P6: the intelligence behind each live headline. Built nightly with the site from the event library's events and
their measured reactions (reactions.py); read by the live labeller (live.py) every ten minutes.

For each kind of news on each instrument (and pooled over the stocks), what followed, measured, never a model's guess:
  size       the typical and the bad-case (80th percentile) abnormal move, in %, and how often a big move followed
  priced     how often the move beat what options had priced for it (the case for owning or selling the event)
  vol        the typical change of front-month IV and of the 25-delta risk reversal (skew) over the window
  flows      the futures positioning that most often followed (long build-up, short covering, ...)
  follow     whether the move usually kept going over the next five sessions or faded
  spill      for a stock, how often its index moved big on the same news
  direction  tested only where hindsight cannot help: (a) clean timing, the stories with an exact time outside market
             hours, so the move is measured from the close before the news; (b) the five sessions AFTER the window,
             which no headline can describe in advance. A group shows an "edge" only if a test survives a
             Benjamini-Hochberg correction across every group tested; "early" when p < 5% before it (shown as
             unproven); otherwise none. (The same-window rate, which headlines written after the move inflate,
             is kept for reference only.)
And one predictive model, the chance of a big move for a story with a given kind, instrument, importance, surprise,
schedule and timing: a logistic regression fitted on events up to 2024 and tested on 2025 onwards; its skill over the
plain base rate (Brier) and its AUC are published with it, and it is used only if it beats the base rate there.

Pure apart from scikit-learn for the model: tested in marketlens/tests/test_news_intel.py.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import eventlib as EL
from . import reactions as RX

SPLIT = pd.Timestamp("2025-01-01", tz="UTC")
MIN_N = EL.MIN_N
SECTOR = {"HDFCBANK": "BANKNIFTY", "ICICIBANK": "BANKNIFTY", "SBIN": "BANKNIFTY", "AXISBANK": "BANKNIFTY", "KOTAKBANK": "BANKNIFTY",
          "BAJFINANCE": "FINNIFTY", "PAYTM": "FINNIFTY", "BSE": "FINNIFTY"}
IMP = {"low": 0, "medium": 1, "high": 2, "critical": 3}
POOL_MAX = 15000
MODEL_MIN_SKILL = 0.02             # the big-move model is shown only if it beats the base rate by 2% (Brier) on 2025 onwards                   # past events kept for the similar-headline search


def _r(x, d=4):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), d)


def _group_stats(g: pd.DataFrame) -> dict | None:
    z = g["z"].dropna()
    if len(z) < MIN_N:
        return None
    a = (g["ar"].dropna().abs() * 100)
    out = {"n": int(len(z)), "big": _r((z.abs() > EL.BIG_Z).mean(), 3), "chance": _r(EL.chance_of(g), 3),
           "move_med": _r(a.median(), 2) if len(a) else None, "move_p80": _r(a.quantile(0.8), 2) if len(a) else None}
    vp = g["vs_priced"].dropna() if "vs_priced" in g else pd.Series(dtype=float)
    if len(vp) >= MIN_N:
        out["beat_priced"] = _r((vp > 1).mean(), 3)
        out["vs_priced"] = _r(vp.median(), 2)
    for c, k in (("d_iv", "d_iv"), ("d_rr", "d_rr")):
        v = g[c].dropna() if c in g else pd.Series(dtype=float)
        if len(v) >= MIN_N:
            out[k] = _r(v.median(), 4)
    if "buildup" in g and g["buildup"].notna().sum() >= MIN_N:
        vc = g["buildup"].value_counts(normalize=True)
        out["flows"] = {"most": str(vc.index[0]), "share": _r(vc.iloc[0], 3)}
    d5 = g.dropna(subset=["ar", "drift5"])
    d5 = d5[d5["ar"] != 0]
    if len(d5) >= MIN_N:
        out["follow"] = _r((np.sign(d5["drift5"]) == np.sign(d5["ar"])).mean(), 3)
    zz = g["z"].dropna()                                          # what could happen on the day: the outcome split
    out["day"] = {"big_up": _r((zz > EL.BIG_Z).mean(), 3), "big_down": _r((zz < -EL.BIG_Z).mean(), 3),
                  "small": _r((zz.abs() <= EL.BIG_Z).mean(), 3), "up": _r((g["ar"].dropna() > 0).mean(), 3) if g["ar"].notna().any() else None,
                  "up_base": _r(g["up_base"].mean(), 3) if "up_base" in g and g["up_base"].notna().sum() >= MIN_N else None}
    f5 = g["drift5"].dropna() if "drift5" in g else pd.Series(dtype=float)
    if len(f5) >= MIN_N:                                          # and from the day after: no headline can describe this in advance
        b5 = g.loc[f5.index, "up5_base"].dropna() if "up5_base" in g else pd.Series(dtype=float)
        out["next5"] = {"n": int(len(f5)), "up": _r((f5 > 0).mean(), 3), "up_base": _r(b5.mean(), 3) if len(b5) >= MIN_N else None,
                        "med": _r(f5.median() * 100, 2),
                        "p20": _r(f5.quantile(0.2) * 100, 2), "p80": _r(f5.quantile(0.8) * 100, 2)}
    out["direction"] = None
    out["direction_tests"] = _direction_tests(g)
    return out


def _direction_tests(g: pd.DataFrame) -> dict:
    """Does the labels' direction read (up / down) say which way the instrument then went, against its usual?"""
    out = {}
    if "view" not in g:
        return out
    v = g[g["view"].isin(["up", "down"])]
    clean = v[(v["ts_quality"] == "exact") & (v["in_session"] == False)] if "in_session" in v else v.iloc[:0]  # noqa: E712
    for name, d, col in (("same_window", v, "ar"), ("clean", clean, "ar"), ("after_5d", v, "drift5")):
        d = d[d[col].notna() & (d[col] != 0)] if col in d else d.iloc[:0]
        if len(d) < 30:
            out[name] = {"n": int(len(d))}
            continue
        hit = (d["view"] == "up") == (d[col] > 0)
        out[name] = {"n": int(len(hit)), "hit": _r(hit.mean(), 3), "p": _r(_hit_p(d["view"] == "up", d[col] > 0, d), 5)}
    return out


def _hit_p(up_view: pd.Series, went_up: pd.Series, d: pd.DataFrame) -> float:
    """Two-sided p that the reads call the direction better (or worse) than chance, where chance is not one half: with
    a share s of 'up' reads and a share u of rises, reads unrelated to the outcome still hit s*u + (1-s)*(1-u) (a rising
    market and mostly bullish headlines would pass a test against one half with no skill at all). Stories on the same
    day share that day's market, so the sample counts at most one case per day."""
    n = len(up_view)
    if n == 0:
        return 1.0
    s_, u = float(up_view.mean()), float(went_up.mean())
    e = s_ * u + (1 - s_) * (1 - u)
    if not 0 < e < 1:
        return 1.0
    days = pd.to_datetime(d["ts"], utc=True).dt.tz_convert("Asia/Kolkata").dt.date.nunique() if "ts" in d else n
    ne = max(min(n, int(days)), 1)
    h = float((up_view == went_up).mean())
    z = (abs(h - e) - 0.5 / n) / math.sqrt(e * (1 - e) / ne)
    return float(min(1.0, math.erfc(max(z, 0) / math.sqrt(2))))


def _decide_direction(groups: dict, q: float = 0.05) -> None:
    """The direction verdict of every group, with the luck check across all of them (clean and after-5d tests together)."""
    tests = [(k, t) for k, g in groups.items() for t in ("clean", "after_5d") if "p" in g.get("direction_tests", {}).get(t, {})]
    ok = EL.bh([groups[k]["direction_tests"][t]["p"] for k, t in tests], q)
    for (k, t), passed in zip(tests, ok):
        r = groups[k]["direction_tests"][t]
        what = "the move right after the news" if t == "clean" else "the drift over the next five sessions"
        lean = "the way the story reads" if r["hit"] > 0.5 else "against the way the story reads"
        verdict = {"test": t, "what": what, "lean": lean, "hit": r["hit"], "n": r["n"], "p": r["p"]}
        if passed:
            groups[k]["direction"] = {**verdict, "level": "edge"}
        elif r["p"] < 0.05 and not groups[k].get("direction"):
            groups[k]["direction"] = {**verdict, "level": "early"}


def spill(ev: pd.DataFrame, panels: dict, kinds: dict) -> pd.DataFrame:
    """For stock events: the reaction of NIFTY and of the stock's sector index over the same window."""
    st = ev[ev["symbol"].map(lambda s: kinds.get(s) == "stock")].drop_duplicates(["id", "symbol"])
    if st.empty:
        return pd.DataFrame()
    st = st.assign(key=st["id"] + "|" + st["symbol"], targets=st["symbol"].map(lambda s: sorted({"NIFTY", SECTOR.get(s, "NIFTY")})))
    rx = RX.reactions(st[["key", "ts", "ts_quality", "targets"]].rename(columns={"key": "id"}), panels, kinds)
    if rx.empty:
        return rx
    rx = rx.rename(columns={"symbol": "index", "id": "key"})
    return rx.merge(st[["key", "symbol", "event_type"]], on="key", how="inner")


FEATURES = ("event_type", "symbol", "importance", "scheduled", "surprise", "exact")


def _design(df: pd.DataFrame, columns: list[str] | None = None) -> tuple[np.ndarray, list[str]]:
    X = pd.DataFrame(index=df.index)
    for c in ("event_type", "symbol", "surprise"):
        X = X.join(pd.get_dummies(df[c].astype(str), prefix=c, dtype=float))
    X["importance"] = df["importance"].map(IMP).fillna(1).astype(float)
    X["scheduled"] = df["scheduled"].fillna(False).astype(bool).astype(float)
    X["exact"] = (df["ts_quality"] == "exact").astype(float)
    if columns is not None:
        X = X.reindex(columns=columns, fill_value=0.0)
    return X.to_numpy(dtype=float), list(X.columns)


def big_move_model(m: pd.DataFrame) -> dict | None:
    """P(big move) from what is known when the story lands: fitted before 2025, tested from 2025, published only with
    its out-of-sample record. None when there is too little to test it."""
    try:
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import roc_auc_score
    except ImportError:                                           # the intelligence is built without the model
        return None
    d = m.dropna(subset=["z"]).copy()
    d["y"] = (d["z"].abs() > EL.BIG_Z).astype(int)
    d["t"] = pd.to_datetime(d["ts"], utc=True)
    tr, te = d[d["t"] < SPLIT], d[d["t"] >= SPLIT]
    if len(tr) < 500 or len(te) < 200 or tr["y"].nunique() < 2 or te["y"].nunique() < 2:
        return None
    Xtr, cols = _design(tr)
    Xte, _ = _design(te, cols)
    clf = LogisticRegression(C=0.5, max_iter=2000).fit(Xtr, tr["y"])
    p = clf.predict_proba(Xte)[:, 1]
    base = float(tr["y"].mean())
    brier, brier0 = float(np.mean((p - te["y"]) ** 2)), float(np.mean((base - te["y"]) ** 2))
    bands = []
    for lo, hi in ((0, .1), (.1, .2), (.2, .35), (.35, .5), (.5, 1.01)):
        sel = (p >= lo) & (p < hi)
        if sel.sum() >= 20:
            bands.append({"band": f"{lo:.2f}-{min(hi, 1):.2f}", "n": int(sel.sum()), "said": _r(p[sel].mean(), 3), "was": _r(te["y"][sel].mean(), 3)})
    full = LogisticRegression(C=0.5, max_iter=2000).fit(*(_design(d)[0], d["y"]))          # the record is the test; the model uses it all
    _, cols_full = _design(d)
    return {"test": {"n": int(len(te)), "auc": _r(roc_auc_score(te["y"], p), 3), "brier": _r(brier, 4), "brier_base": _r(brier0, 4),
                     "skill": _r(1 - brier / brier0, 3), "bands": bands, "from": str(SPLIT.date())},
            "use": bool(1 - brier / brier0 >= MODEL_MIN_SKILL), "base": _r(float(d["y"].mean()), 4), "intercept": float(full.intercept_[0]),
            "coef": {c: round(float(w), 4) for c, w in zip(cols_full, full.coef_[0]) if abs(w) > 1e-6}}


def p_big(model: dict | None, row: dict) -> float | None:
    """The model's chance of a big move for one story (row: event_type, symbol, importance, scheduled, surprise, exact)."""
    if not model or not model.get("use"):
        return None
    w = model["coef"]
    s = model["intercept"]
    s += w.get(f"event_type_{row.get('event_type')}", 0.0) + w.get(f"symbol_{row.get('symbol')}", 0.0) + w.get(f"surprise_{row.get('surprise')}", 0.0)
    s += w.get("importance", 0.0) * IMP.get(row.get("importance"), 1) + w.get("scheduled", 0.0) * float(bool(row.get("scheduled")))
    s += w.get("exact", 0.0) * float(bool(row.get("exact")))
    return float(1 / (1 + math.exp(-s)))


def build(ev: pd.DataFrame, rx: pd.DataFrame, panels: dict, kinds: dict, lib: dict | None = None) -> dict:
    """The nightly intelligence file: per-group outcome statistics, the big-move model and its test, and the pool of
    past events the live labeller searches for similar headlines."""
    if ev.empty or rx.empty:
        return {"v": 1, "groups": {}, "model": None, "pool": []}
    cols = ["id", "symbol", "event_type", "view", "surprise", "ts", "ts_quality", "importance", "title"]
    cols = [c for c in cols if c not in rx or c in ("id", "symbol")] + [c for c in ("scheduled",) if c in ev]
    m = rx.merge(ev[cols], on=["id", "symbol"], how="inner")
    if "scheduled" not in m:
        m["scheduled"] = False
    groups = {}
    for (et, sym), g in m.groupby(["event_type", "symbol"]):
        s = _group_stats(g)
        if s:
            groups[f"{et}|{sym}"] = s
    stocks = m[m["symbol"].map(lambda x: kinds.get(x) == "stock")]
    for et, g in stocks.groupby("event_type"):
        s = _group_stats(g)
        if s:
            groups[f"{et}|STOCKS"] = s
    read = m[m["view"].isin(["up", "down"])]                     # the same, split by how the story reads for the instrument
    for (et, sym, v), g in read.groupby(["event_type", "symbol", "view"]):
        s = _group_stats(g)
        if s:
            groups[f"{et}|{sym}|{v}"] = s
    for (et, v), g in read[read["symbol"].map(lambda x: kinds.get(x) == "stock")].groupby(["event_type", "view"]):
        s = _group_stats(g)
        if s:
            groups[f"{et}|STOCKS|{v}"] = s
    sp = spill(ev, panels, kinds)
    if not sp.empty:
        for (et, sym), g in sp.groupby(["event_type", "symbol"]):
            for idx, gi in g.groupby("index"):
                z = gi["z"].dropna()
                if len(z) >= MIN_N and f"{et}|{sym}" in groups:
                    groups[f"{et}|{sym}"].setdefault("spill", {})[idx] = _r((z.abs() > EL.BIG_Z).mean(), 3)
    for g in (lib or {}).get("groups", []):                          # the library's luck check and clean timing, kept beside
        k = f"{g['event_type']}|{g['symbol']}"
        if k in groups:
            groups[k]["notable"] = bool(g.get("notable"))
            groups[k]["scheduled"] = bool(g.get("scheduled"))
            if g.get("clean"):
                groups[k]["clean"] = {"n": g["clean"]["n"], "big": _r(g["clean"]["big"], 3), "notable": bool(g["clean"].get("notable"))}
    _decide_direction(groups)
    mm = m.assign(exact=m["ts_quality"] == "exact")
    model = big_move_model(mm)
    pool = m.dropna(subset=["z"]).sort_values("ts", ascending=False).head(POOL_MAX)
    pool = [{"d": str(pd.Timestamp(r.ts).tz_convert("Asia/Kolkata").date()), "t": str(r.title)[:130], "k": r.event_type, "s": r.symbol,
             "mv": _r(r.ar * 100 if r.ar is not None and math.isfinite(r.ar) else None, 2), "z": _r(r.z, 2),
             "pr": _r(getattr(r, "vs_priced", None), 2), "iv": _r(getattr(r, "d_iv", None), 4), "f5": _r(getattr(r, "drift5", None), 4)}
            for r in pool.itertuples()]
    return {"v": 1, "big_z": EL.BIG_Z, "chance": EL.CHANCE, "split": str(SPLIT.date()), "groups": groups, "model": model, "pool": pool,
            "sector": SECTOR}
