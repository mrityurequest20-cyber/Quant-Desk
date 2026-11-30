"""The track record: does what MarketLens says hold up on data it did not see?

Each reading the app prints is turned into a claim that could fail, and checked only on sessions after SPLIT, with every
percentile taken from the trailing year (no look-ahead, nothing fitted). A claim holds when its effect points the way the
app says and clears a two-sided 95% test against its own base rate; otherwise it is reported as weak or as not holding,
in the same words. The point is honesty: a reading that does not work says so on the page.

Input: the per-symbol daily panels the build writes (close, iv30, rv21, pcr_oi, ...). Output: a JSON-ready dict.
Pure: tested in marketlens/tests/test_trackrecord.py."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

SPLIT = pd.Timestamp("2024-07-01")
NULL_TOL = 0.05          # a "no signal" / "priced right" claim holds only if its 95% interval stays within 5 points of the base
YEAR = 252


def _pct_rank(s: pd.Series, n: int = YEAR) -> pd.Series:
    """Today's percentile against the trailing year, today included (0..1); NaN until 120 sessions exist."""
    return s.rolling(n, min_periods=120).apply(lambda w: (w[:-1] < w[-1]).mean() if np.isfinite(w[-1]) else np.nan, raw=True)


def _rv(lr: pd.Series, n: int) -> pd.Series:
    return lr.rolling(n, min_periods=max(3, n - 1)).std() * math.sqrt(YEAR)


def _fwd_rv(lr: pd.Series, n: int) -> pd.Series:
    """The realised vol of the NEXT n sessions (t+1..t+n), annualised; NaN where the future is not known yet."""
    return _rv(lr, n).shift(-n)


def features(panel: pd.DataFrame) -> pd.DataFrame:
    p = panel.sort_index().copy()
    p.index = pd.to_datetime(p.index)
    c = p["close"].astype(float)
    lr = np.log(c).diff()
    f = pd.DataFrame(index=p.index)
    f["iv30"] = p.get("iv30")
    f["rv21"] = p.get("rv21") if "rv21" in p else _rv(lr, 21)
    f["rv5"], f["rv63"] = _rv(lr, 5), _rv(lr, 63)
    f["frv21"], f["frv10"] = _fwd_rv(lr, 21), _fwd_rv(lr, 10)
    f["r5"] = np.log(c.shift(-5) / c)                            # the next five sessions' return
    f["iv30_10"] = f["iv30"].shift(-10)
    f["gap"] = f["iv30"] - f["rv21"]
    f["iv_p"] = _pct_rank(f["iv30"])
    f["pcr_p"] = _pct_rank(p["pcr_oi"].astype(float)) if "pcr_oi" in p else np.nan
    f["comp"] = f["rv5"] / f["rv63"]
    return f


def _share_test(hits: int, n: int, base: float, h: int = 1, dates: int | None = None) -> float | None:
    """z of an observed share against a base share (binomial). Overlapping h-session windows are not independent, so the
    test counts n / h cases. Instruments pooled on the same dates are not independent either (a market-wide day moves
    them all): the sample is capped at the distinct dates / h, as if every instrument on a date were one case. The
    truth lies between; the cap is the conservative end."""
    if base is None or n < 30 or not 0 < base < 1:
        return None
    ne = max(min(n, dates if dates else n) / max(h, 1), 1)
    return (hits / n - base) / math.sqrt(base * (1 - base) / ne)


def _null_verdict(share: float | None, base: float, n: int, h: int, dates: int, tol: float, off: tuple[str, str]) -> tuple[str, float | None, float | None]:
    """For a claim that something does NOT happen (no signal, priced right), failing to find a difference is not
    proof: a small or noisy sample fails to find one too. The claim holds only when the whole 95% interval of the
    share lies within tol of the base (an equivalence test); a clear difference beyond tol is the opposite; anything
    else is too noisy to tell. Returns (verdict, z, half-width of the interval). off: the words for below / above."""
    if share is None or n < 30 or not 0 < base < 1:
        return "too few cases", None, None
    ne = max(min(n, dates or n) / max(h, 1), 1)
    se = math.sqrt(base * (1 - base) / ne)
    z, half, d = (share - base) / se, 1.96 * se, share - base
    if abs(d) + half <= tol:
        return "holds", z, half
    if abs(z) > 1.96 and abs(d) > tol:
        return (off[0] if d < 0 else off[1]), z, half
    return "too noisy to tell", z, half


def _nd(f: pd.DataFrame) -> int:
    """The distinct dates behind a pooled sample."""
    return int(pd.Index(f.index).nunique())


def _verdict(z: float | None, want: int, n: int) -> str:
    if z is None or n < 30:
        return "too few cases"
    if want * z > 1.96:
        return "holds"
    if want * z < -1.96:
        return "the opposite happened"
    return "no edge over the base rate"


def _claim(cid, reading, test, n, share, base, want, extra=None, unit="share", h=1, dates=None):
    z = _share_test(round(share * n), n, base, h, dates) if share is not None else None
    return {"id": cid, "reading": reading, "test": test, "n": int(n), "share": share, "base": base, "z": z,
            "verdict": _verdict(z, want, n), "unit": unit, **(extra or {})}


def study(panels: dict[str, pd.DataFrame], since: pd.Timestamp = SPLIT) -> dict:
    """Every claim, pooled over all instruments, judged only on sessions from `since` on."""
    fs = []
    for sym, p in panels.items():
        if p is None or len(p) < 300 or "close" not in p:
            continue
        f = features(p)
        f = f[f.index >= since]
        f["sym"] = sym
        fs.append(f)
    if not fs:
        return {"claims": [], "since": str(since.date()), "instruments": 0}
    F = pd.concat(fs)
    out = []

    # 1. "option sellers are usually paid a premium": IV30 above the realised vol of the next 21 sessions
    d = F.dropna(subset=["iv30", "frv21"])
    out.append(_claim("vrp", "Options usually price more movement than then happens",
                      "IV30 above the volatility of the next 21 sessions", len(d), float((d.iv30 > d.frv21).mean()) if len(d) else None, 0.5, +1, h=21, dates=_nd(d)))

    # 2. "options are rich / cheap" against the past month: does it tell which way the next month goes?
    rich, cheap = d[d.gap > 0.005], d[d.gap < -0.005]
    base = float((d.frv21 > d.iv30).mean()) if len(d) else None
    out.append(_claim("cheap", "\"Options are cheap\" (IV30 below last month's movement)",
                      "the next 21 sessions then move more than IV30 priced", len(cheap),
                      float((cheap.frv21 > cheap.iv30).mean()) if len(cheap) else None, base, +1,
                      {"base_label": "all days"}, h=21, dates=_nd(cheap)))
    out.append(_claim("rich", "\"Options are expensive\" (IV30 above last month's movement)",
                      "the next 21 sessions then move less than IV30 priced", len(rich),
                      float((rich.frv21 < rich.iv30).mean()) if len(rich) else None, 1 - base if base is not None else None, +1,
                      {"base_label": "all days"}, h=21, dates=_nd(rich)))

    # 3. "quiet spells tend to end with bigger moves": RV5/RV63 < 0.6, then the next 10 sessions move more than the last 5
    q = F.dropna(subset=["comp", "frv10", "rv5"])
    quiet = q[q.comp < 0.6]
    base_q = float((q.frv10 > q.rv5).mean()) if len(q) else None
    out.append(_claim("quiet", "\"Quiet weeks usually get livelier\"",
                      "after a quiet week (RV5 under 0.6× RV63) the next 10 sessions move more than the quiet week", len(quiet),
                      float((quiet.frv10 > quiet.rv5).mean()) if len(quiet) else None, base_q, +1, {"base_label": "all weeks"}, h=10, dates=_nd(quiet)))
    # the stricter reading: bigger than the instrument's normal (RV63), not just bigger than an unusually quiet week
    base_q2 = float((q.frv10 > q.rv63).mean()) if len(q) else None
    out.append(_claim("quiet2", "\"...but calm tends to last\" (the app used to say quiet spells end in bigger moves)",
                      "after a quiet week the next 10 sessions stay below the instrument's usual (RV63)", len(quiet),
                      float((quiet.frv10 <= quiet.rv63).mean()) if len(quiet) else None, 1 - base_q2 if base_q2 is not None else None, +1, {"base_label": "all weeks"}, h=10, dates=_nd(quiet)))

    # 4. high IV rank comes down: IV30 in the top fifth of its year is lower ten sessions later
    v = F.dropna(subset=["iv_p", "iv30", "iv30_10"])
    hi = v[v.iv_p >= 0.8]
    base_v = float((v.iv30_10 < v.iv30).mean()) if len(v) else None
    out.append(_claim("ivrank", "High IV (top fifth of its year) tends to come down",
                      "IV30 is lower ten sessions later", len(hi), float((hi.iv30_10 < hi.iv30).mean()) if len(hi) else None,
                      base_v, +1, {"base_label": "all days"}, h=10, dates=_nd(hi)))

    # 5. the priced move: one implied standard deviation over five sessions should hold about 68% of weeks
    m = F.dropna(subset=["iv30", "r5"])
    sd5 = m.iv30 * math.sqrt(7 / 365)
    inside = float((m.r5.abs() <= sd5).mean()) if len(m) else None
    v5, z5, h5 = _null_verdict(inside, 0.6827, len(m), 5, _nd(m), NULL_TOL, ("wider than priced", "narrower than priced"))
    out.append({"id": "move", "reading": "The expected move (one standard deviation from IV)",
                "test": "the next five sessions stay inside ±1 sd about 68% of the time", "n": int(len(m)), "share": inside, "base": 0.6827,
                "z": z5, "pm": h5, "tol": NULL_TOL, "unit": "share", "verdict": v5, "base_label": "a fair price"})

    # 6. "a high PCR is crowding, not a signal": the top tenth of PCR says nothing about the next five sessions
    pc = F.dropna(subset=["pcr_p", "r5"])
    base_up = float((pc.r5 > 0).mean()) if len(pc) else None
    for lab, sel, txt in (("pcr_hi", pc[pc.pcr_p >= 0.9], "PCR in the top tenth of its year"), ("pcr_lo", pc[pc.pcr_p <= 0.1], "PCR in the bottom tenth of its year")):
        share = float((sel.r5 > 0).mean()) if len(sel) else None
        v, z, hw = _null_verdict(share, base_up, len(sel), 5, _nd(sel), NULL_TOL, ("does not hold", "does not hold")) if base_up else ("too few cases", None, None)
        out.append({"id": lab, "reading": "\"PCR is crowding, not a signal\"", "test": f"{txt}: the next five sessions rise",
                    "n": int(len(sel)), "share": share, "base": base_up, "z": z, "pm": hw, "tol": NULL_TOL, "unit": "share", "base_label": "all days",
                    "verdict": v})

    return {"claims": out, "since": str(since.date()), "instruments": int(F.sym.nunique()),
            "first": str(F.index.min().date()), "last": str(F.index.max().date())}


def nifty_only(panels: dict[str, pd.DataFrame]) -> dict:
    p = panels.get("NIFTY")
    return study({"NIFTY": p}) if p is not None else {"claims": []}
