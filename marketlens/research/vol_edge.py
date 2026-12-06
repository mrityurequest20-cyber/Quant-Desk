"""Study: sharper odds under the Lens, and a second opinion on volatility. Spec: research/SPEC_vol_edge.md
(pass bars fixed before any result was seen).

    python -m marketlens.research.vol_edge --warehouse <folder of warehouse parquet> --out <folder>

Writes <out>/vol_edge.json (every number below) and caches each instrument's daily frame in <out>/cache/.
Plain numpy: logistic regression by Newton steps, least squares by lstsq, Newey-West by hand.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .. import universe as U
from ..engine import vol as V
from ..engine.data import Warehouse

SPLIT = pd.Timestamp("2024-01-01")
BUCKETS = [(1, 3, "1-3"), (4, 8, "4-8"), (9, 20, "9-20"), (21, 45, "21-45")]
H = 21                                    # sessions ahead for the vol forecast
INDEX_EVENTS = ("rbi", "budget", "election")
ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- data
def trailing_rank(x: pd.Series, n: int = 252, min_n: int = 126) -> pd.Series:
    """Today's value's percentile among the previous n values (no look-ahead)."""
    v = x.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    for i in range(len(v)):
        if not np.isfinite(v[i]):
            continue
        w = v[max(0, i - n):i]
        w = w[np.isfinite(w)]
        if len(w) >= min_n:
            out[i] = (w < v[i]).mean()
    return pd.Series(out, index=x.index)


def frame(wh: Warehouse, inst: U.Instrument) -> pd.DataFrame:
    """One row per trading day: spot OHLC, IV30, and the front expiry's priced move and what happened by expiry."""
    opt = wh.options(inst.symbol)
    if opt.empty:
        return pd.DataFrame()
    asof = opt["date"].max()
    lots = opt.groupby("date")["lot"].median()
    spot_raw = wh.spot(inst.symbol)
    spot, _ = V.adjust_splits(spot_raw, lots, inst.kind)
    spot = spot[spot.index <= asof].copy()
    t, _ = V.expiry_table(opt)
    if inst.kind == "stock":
        market = wh.spot("NIFTY")["close"]
        actions = V.corporate_actions(opt, spot_raw["close"], market)
        t = V.drop_action_windows(t, actions)
        rm = np.log(market).diff()
        for a in actions:
            d = pd.Timestamp(a["date"])
            jump = a["move"] - (rm.get(d, 0.0) if np.isfinite(rm.get(d, np.nan)) else 0.0)
            spot.loc[spot.index < d, ["open", "high", "low", "close"]] *= np.exp(jump)
    df = spot[["open", "high", "low", "close"]].astype(float).copy()
    df["iv30"] = V.constant_maturity(t, 30).reindex(df.index)

    # the front expiry with >= 1 day to go, as move_scorecard reads it
    f = t[(t["days"] >= 1) & t["implied_move"].notna()].sort_values(["date", "days"]).drop_duplicates("date")
    f = f.set_index("date")[["expiry", "days", "implied_move"]]
    df = df.join(f, how="left")
    idx = df.index
    pos = idx.searchsorted(df["expiry"].fillna(pd.Timestamp("2200-01-01")).to_numpy(), side="right") - 1
    pos = np.clip(pos, 0, len(idx) - 1)
    s_exp = df["close"].to_numpy()[pos]
    s_exp_date = idx[pos]
    ok = df["expiry"].notna().to_numpy() & (s_exp_date >= (df["expiry"] - pd.Timedelta(days=4)).to_numpy()) \
        & (df["expiry"] <= idx.max()).to_numpy()
    df["realised"] = np.where(ok, np.abs(s_exp - df["close"].to_numpy()) / df["close"].to_numpy(), np.nan)
    df["symbol"], df["kind"] = inst.symbol, inst.kind
    return df


def events_for(wh: Warehouse, inst: U.Instrument) -> list[tuple[pd.Timestamp, bool]]:
    """(event day, after the close?) for the instrument: results for a stock, RBI/budget/election days for an index."""
    if inst.kind == "stock":
        r = pd.read_csv(ROOT / "data" / "results_events.csv")
        r = r[r["symbol"] == inst.symbol]
        ts = pd.to_datetime(r["ts_ist"], errors="coerce").dropna()
        return [(x.normalize(), (x.hour, x.minute) >= (15, 30)) for x in ts]
    m = wh.macro_events()
    m = m[m["kind"].isin(INDEX_EVENTS)]
    return [(pd.Timestamp(x).normalize(), False) for x in m["date"].unique()]


def event_flag(df: pd.DataFrame, evs) -> np.ndarray:
    """1 where an event falls after today's close and on or before the expiry."""
    out = np.zeros(len(df))
    if not evs:
        return out
    days = np.array([e[0] for e in evs], dtype="datetime64[ns]")
    late = np.array([e[1] for e in evs])
    d = df.index.to_numpy(dtype="datetime64[ns]")
    ex = df["expiry"].to_numpy(dtype="datetime64[ns]")
    for i in range(len(df)):
        if np.isnat(ex[i]):
            continue
        hit = ((days > d[i]) | ((days == d[i]) & late)) & (days <= ex[i])
        out[i] = float(hit.any())
    return out


def load(warehouse: Path, cache: Path, say=print) -> pd.DataFrame:
    cache.mkdir(parents=True, exist_ok=True)
    wh = Warehouse(warehouse)
    vix = wh.spot("INDIAVIX")["close"].astype(float)
    vix_rank = trailing_rank(vix)
    out = []
    for inst in U.ALL:
        p = cache / f"{inst.symbol.replace('&', '_')}.parquet"
        if p.exists():
            df = pd.read_parquet(p)
        else:
            say(f"  {inst.symbol} ...")
            df = frame(wh, inst)
            if df.empty:
                continue
            df["event"] = event_flag(df, events_for(wh, inst))
            df.to_parquet(p)
        df = df.copy()
        df["vix_rank"] = vix_rank.reindex(df.index).to_numpy()
        out.append(df)
    return pd.concat(out).rename_axis("date").reset_index()


# ---------------------------------------------------------------- features
def add_vol_features(g: pd.DataFrame) -> pd.DataFrame:
    """Per instrument: HAR inputs, the 21-session-ahead realised vol, IV rank."""
    g = g.sort_values("date").copy()
    r = np.log(g["close"]).diff()
    pk = np.log(g["high"] / g["low"]) ** 2 / (4 * np.log(2))
    good = np.isfinite(pk) & (g["high"] > g["low"])
    dv = np.where(good, pk, r ** 2)                     # daily variance proxy
    dv = pd.Series(dv, index=g.index).where(lambda x: x > 0)
    floor = dv.rolling(252, min_periods=20).quantile(0.02)
    dv = dv.fillna(floor)
    for k in (1, 5, 22):
        g[f"v{k}"] = dv.rolling(k, min_periods=max(1, int(k * 0.8))).mean() * 252
    g["rv_fwd"] = np.sqrt((r ** 2).rolling(H, min_periods=H).mean().shift(-H) * 252)
    g["iv_rank"] = trailing_rank(g["iv30"]).to_numpy()
    g["sessions"] = [np.busday_count(d.date(), e.date()) if pd.notna(e) else np.nan
                     for d, e in zip(g["date"], g["expiry"])]
    return g


def bucket_of(days: pd.Series) -> pd.Series:
    out = pd.Series(np.nan, index=days.index, dtype=object)
    for lo, hi, lab in BUCKETS:
        out[days.between(lo, hi)] = lab
    return out


# ---------------------------------------------------------------- B: vol forecast
def design(df: pd.DataFrame, cols: list[str], syms: list[str]) -> np.ndarray:
    X = [np.log(df[c].to_numpy()) for c in cols]
    D = [(df["symbol"] == s).to_numpy().astype(float) for s in syms]       # one intercept per instrument
    return np.column_stack(X + D)


def fit_ols(X, y):
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    s2 = float(np.mean((y - X @ beta) ** 2))
    return beta, s2


def qlike(rv2, f2):
    x = rv2 / f2
    return x - np.log(x) - 1


def newey_west_t(d: np.ndarray, lags: int = H) -> float:
    d = d[np.isfinite(d)]
    n = len(d)
    u = d - d.mean()
    s = u @ u / n
    for l in range(1, lags + 1):
        s += 2 * (1 - l / (lags + 1)) * (u[l:] @ u[:-l]) / n
    return float(d.mean() / np.sqrt(s / n))


MODELS = {"IV": ["iv30"], "HAR": ["v1", "v5", "v22"], "Both": ["v1", "v5", "v22", "iv30"]}


def study_b(df: pd.DataFrame) -> tuple[dict, dict]:
    """Returns the results and, per model, (beta, s2, syms) for use in A."""
    need = ["rv_fwd", "iv30", "v1", "v5", "v22"]
    d = df.dropna(subset=need)
    d = d[(d[need] > 0).all(axis=1)]
    tr, te = d[d["date"] < SPLIT], d[d["date"] >= SPLIT]
    syms = sorted(tr["symbol"].unique())
    te = te[te["symbol"].isin(syms)]
    res, fits, losses = {}, {}, {}
    for name, cols in MODELS.items():
        beta, s2 = fit_ols(design(tr, cols, syms), np.log(tr["rv_fwd"].to_numpy()))
        mu = design(te, cols, syms) @ beta
        f2 = np.exp(2 * mu + 2 * s2)                    # E[vol^2] under a lognormal log-vol error
        L = qlike(te["rv_fwd"].to_numpy() ** 2, f2)
        losses[name] = pd.Series(L, index=te.index)
        res[name] = {"qlike": float(np.mean(L)), "coef": dict(zip(cols, np.round(beta[:len(cols)], 4).tolist())),
                     "rmse_logvol": float(np.sqrt(np.mean((np.log(te["rv_fwd"].to_numpy()) - mu) ** 2)))}
        fits[name] = (beta, s2, syms, cols)
    diff = (losses["IV"] - losses["Both"]).groupby(te["date"]).mean().sort_index().to_numpy()
    gain = 1 - res["Both"]["qlike"] / res["IV"]["qlike"]
    t = newey_west_t(diff)
    res["test"] = {"n_train": int(len(tr)), "n_test": int(len(te)), "symbols": len(syms),
                   "qlike_gain_vs_iv": round(gain, 4), "nw_t": round(t, 2),
                   "har_gain_vs_iv": round(1 - res["HAR"]["qlike"] / res["IV"]["qlike"], 4),
                   "pass": bool(gain >= 0.03 and t >= 2)}
    return res, fits


def har_move(df: pd.DataFrame, fit) -> np.ndarray:
    """The HAR model's forecast of the move to expiry, as a fraction of spot (annual vol x sqrt(sessions/252)),
    scaled like the straddle (E|x| = sigma * sqrt(2/pi))."""
    beta, s2, syms, cols = fit
    ok = df[cols].gt(0).all(axis=1) & df["symbol"].isin(syms)
    mu = np.full(len(df), np.nan)
    mu[ok.to_numpy()] = design(df[ok], cols, syms) @ beta
    sig = np.exp(mu + s2 / 2)
    return sig * np.sqrt(np.clip(df["sessions"].to_numpy(dtype=float), 0.5, None) / 252) * np.sqrt(2 / np.pi)


# ---------------------------------------------------------------- A: odds
def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def fit_logit(X, y, offset, iters=50, ridge=1e-6):
    b = np.zeros(X.shape[1])
    for _ in range(iters):
        eta = offset + X @ b
        p = 1 / (1 + np.exp(-eta))
        W = p * (1 - p)
        H_ = X.T @ (X * W[:, None]) + ridge * np.eye(X.shape[1])
        step = np.linalg.solve(H_, X.T @ (y - p) - ridge * b)
        b += step
        if np.max(np.abs(step)) < 1e-8:
            break
    return b


def baseline(tr: pd.DataFrame, x: pd.DataFrame, min_n: int = 100) -> pd.Series:
    """Exactly what the Lens shows (lens.js horizonBucket), fitted on train: the instrument's rate for the bucket when
    the bucket has >= min_n cases, else the instrument's rate over all horizons; an instrument with no train history
    (listed later) gets the group's train rate."""
    cell = tr.groupby(["symbol", "bucket"])["inside"].agg(["mean", "count"])
    cell = cell[cell["count"] >= min_n]["mean"]
    key = pd.MultiIndex.from_arrays([x["symbol"], x["bucket"]])
    p0 = pd.Series(cell.reindex(key).to_numpy(), index=x.index)
    every = tr.groupby("symbol")["inside"].mean()
    return p0.fillna(pd.Series(every.reindex(x["symbol"]).to_numpy(), index=x.index)).fillna(float(tr["inside"].mean()))


FEATS = ["iv_rank", "event", "vix_rank", "lratio"]


def study_a(df: pd.DataFrame, seed: int = 7, draws: int = 2000) -> dict:
    d = df.dropna(subset=["realised", "implied_move", "days"]).copy()
    d = d[(d["days"] >= 1) & (d["days"] <= 45)]
    d["bucket"] = bucket_of(d["days"])
    d["inside"] = (d["realised"] <= d["implied_move"]).astype(float)
    d = d.dropna(subset=["bucket"])
    # the baseline is fitted on every train row, as the app's rate is; the model and the scoring use the rows that
    # have all the features, the same rows for both
    every_tr = d[d["date"] < SPLIT]
    d = d.dropna(subset=FEATS)
    tr, te = d[d["date"] < SPLIT].copy(), d[d["date"] >= SPLIT].copy()
    tr["p0"], te["p0"] = baseline(every_tr, tr), baseline(every_tr, te)
    te = te.dropna(subset=["p0"])
    mu = tr[FEATS].mean()
    sd = tr[FEATS].std().replace(0, 1)
    Z = lambda x: np.column_stack([np.ones(len(x))] + [((x[c] - mu[c]) / sd[c]).to_numpy() for c in FEATS])
    b = fit_logit(Z(tr), tr["inside"].to_numpy(), logit(tr["p0"].to_numpy()))
    te["p1"] = 1 / (1 + np.exp(-(logit(te["p0"].to_numpy()) + Z(te) @ b)))
    y = te["inside"].to_numpy()
    b0 = (te["p0"] - y) ** 2
    b1 = (te["p1"] - y) ** 2
    skill = 1 - b1.mean() / b0.mean()
    # bootstrap over whole expiries (the windows overlap within an expiry)
    cl = (te["symbol"] + "|" + te["expiry"].astype(str)).to_numpy()
    u, inv = np.unique(cl, return_inverse=True)
    s0 = np.bincount(inv, weights=b0.to_numpy())
    s1 = np.bincount(inv, weights=b1.to_numpy())
    rng = np.random.default_rng(seed)
    boots = []
    for _ in range(draws):
        w = np.bincount(rng.integers(0, len(u), len(u)), minlength=len(u))
        boots.append(1 - (w @ s1) / (w @ s0))
    lo, hi = np.percentile(boots, [5, 95])
    # calibration slope on test
    cs = fit_logit(np.column_stack([np.ones(len(te)), logit(te["p1"].to_numpy())]), y, np.zeros(len(te)))[1]
    # what a reader would see: the model's odds in fifths, against what happened
    te["q"] = pd.qcut(te["p1"], 5, labels=False, duplicates="drop")
    rel = te.groupby("q").agg(said=("p1", "mean"), happened=("inside", "mean"), n=("inside", "size"),
                              base=("p0", "mean")).round(3).reset_index(drop=True).to_dict("records")
    # each condition alone on test: inside rate against the baseline's
    cond = {}
    for c, cuts in (("iv_rank", [0, .2, .8, 1.01]), ("vix_rank", [0, .2, .8, 1.01]), ("lratio", None), ("event", [-.5, .5, 1.5])):
        q = pd.qcut(te[c], 3, labels=["low", "mid", "high"]) if cuts is None else pd.cut(te[c], cuts, right=False)
        g = te.groupby(q, observed=True).agg(happened=("inside", "mean"), base=("p0", "mean"), n=("inside", "size"))
        cond[c] = {str(i): {k2: round(float(v), 3) for k2, v in r.items()} for i, r in g.iterrows()}
    return {"n_train": int(len(tr)), "n_test": int(len(te)), "expiries_test": int(len(u)),
            "inside_test": round(float(y.mean()), 4), "brier_base": round(float(b0.mean()), 5),
            "brier_model": round(float(b1.mean()), 5), "skill": round(float(skill), 4),
            "skill_90": [round(float(lo), 4), round(float(hi), 4)], "calib_slope": round(float(cs), 3),
            "coef_per_sd": dict(zip(FEATS, np.round(b[1:], 4).tolist())), "reliability": rel, "by_condition": cond,
            "pass": bool(skill >= 0.01 and lo > 0 and 0.7 <= cs <= 1.3)}


# ---------------------------------------------------------------- run
def run(warehouse: Path, out: Path, say=print) -> dict:
    raw = load(warehouse, out / "cache", say)
    df = pd.concat([add_vol_features(g) for _, g in raw.groupby("symbol")], ignore_index=True)
    res = {"split": str(SPLIT.date()), "last_day": str(df["date"].max().date())}
    for grp, kinds in (("indices", ("index",)), ("stocks", ("stock",))):
        g = df[df["kind"].isin(kinds)].copy()
        b, fits = study_b(g)
        g["lratio"] = np.log(g["implied_move"] / har_move(g, fits["HAR"]))
        g.loc[~np.isfinite(g["lratio"]), "lratio"] = np.nan
        a = study_a(g)
        res[grp] = {"A_odds": a, "B_vol": b}
        say(f"{grp}: A skill {a['skill']:+.4f} [{a['skill_90'][0]:+.4f}, {a['skill_90'][1]:+.4f}] slope {a['calib_slope']}"
            f" pass={a['pass']} | B gain {b['test']['qlike_gain_vs_iv']:+.4f} t={b['test']['nw_t']} pass={b['test']['pass']}")
    (out / "vol_edge.json").write_text(json.dumps(res, indent=1, default=float))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--warehouse", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    run(a.warehouse, a.out)


if __name__ == "__main__":
    main()
