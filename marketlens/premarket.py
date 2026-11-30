"""The morning pre-market snapshot (python -m marketlens premarket --site DIR).

Reads the nightly model (DIR/data/premarket_model.json, from the MarketLens build), then:
  * GIFT NIFTY from NSE's market status (the NSE IX NIFTY future: last, expiry, time)
  * the overnight cues from Yahoo, read exactly as the gap model was fitted: the latest US daily bar against the one
    before it (S&P 500 futures, CBOE VIX in points, the dollar index), plus Asia, crude, gold, the rupee and the US
    10-year for the page
and writes DIR/data/premarket.json through engine/premarket.py's snapshot(). Public data, read-only GETs. A source
that fails is said and left out; the panel shows what it has and says what it lacks.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import premarket as PM

IST = "Asia/Kolkata"
CUES = {  # name -> (yahoo ticker, label, points?)
    "es": ("ES=F", "S&P 500 futures", False), "nq": ("NQ=F", "Nasdaq 100 futures", False),
    "usvix": ("^VIX", "CBOE VIX (pts)", True), "dxy": ("DX-Y.NYB", "US dollar index", False),
    "n225": ("^N225", "Nikkei 225", False), "hsi": ("^HSI", "Hang Seng", False), "kospi": ("^KS11", "Kospi", False),
    "brent": ("BZ=F", "Brent crude", False), "gold": ("GC=F", "Gold", False), "inr": ("INR=X", "USD/INR", False),
    "ust": ("^TNX", "US 10-year yield (pts)", True),
}


def cue_changes(closes: dict[str, pd.Series], today: pd.Timestamp) -> dict:
    """Each cue's latest daily bar dated before today against the bar before it (log return, or points). Asia trades
    in India's morning: for those, today's bar if there is one, against the one before."""
    out = {}
    for k, (tk, _, pts) in CUES.items():
        s = closes.get(tk)
        if s is None or len(s.dropna()) < 2:
            out[k] = None
            continue
        s = s.dropna().sort_index()
        s.index = pd.to_datetime(s.index).tz_localize(None).normalize()
        live_today = k in ("n225", "hsi", "kospi")
        s = s[s.index <= today] if live_today else s[s.index < today]
        if len(s) < 2:
            out[k] = None
            continue
        a, b = float(s.iat[-2]), float(s.iat[-1])
        out[k] = (b - a) if pts else (math.log(b / a) if a > 0 and b > 0 else None)
    return out


def fetch_closes(tickers, download=None) -> dict[str, pd.Series]:
    if download is None:
        import yfinance as yf

        def download(t):
            return yf.download(t, period="10d", interval="1d", progress=False, auto_adjust=False)
    out = {}
    for t in tickers:
        try:
            df = download(t)
            c = df["Close"]
            if isinstance(c, pd.DataFrame):
                c = c.iloc[:, 0]
            out[t] = c.astype(float)
        except Exception as e:                                      # noqa: BLE001 - one cue failing skips only itself
            print(f"  cue {t}: {e!s:.120}")
    return out


def fetch_gift() -> dict | None:
    try:
        from quantdesk.data import nse as N
        j, _, _ = N.NSE().api("/api/marketStatus")
        g = N.parse_gift(j)
        if not len(g):
            return None
        r = g.iloc[0]
        return {"last": float(r["last"]), "expiry": str(r["expiry"]), "ts": pd.Timestamp(r["ts"]).strftime("%Y-%m-%d %H:%M")}
    except Exception as e:                                          # noqa: BLE001
        print(f"  GIFT NIFTY: {e!s:.160}")
        return None


def run(site: Path, now: pd.Timestamp | None = None, gift=None, closes=None) -> dict | None:
    now = now or pd.Timestamp.now(tz=IST)
    mp = Path(site) / "data" / "premarket_model.json"
    if not mp.exists():
        print("no premarket_model.json: the nightly build has not made one yet")
        return None
    m = json.loads(mp.read_text())
    ctx = m["ctx"]
    today = now.tz_localize(None).normalize() if now.tzinfo is None else now.tz_convert(IST).tz_localize(None).normalize()
    if str(today.date()) < ctx.get("next_session", ""):
        print(f"{today.date()} is not a trading session (next: {ctx.get('next_session')}): nothing written")
        return None
    gift = fetch_gift() if gift is None else gift
    closes = fetch_closes([t for t, _, _ in CUES.values()]) if closes is None else closes
    cues = cue_changes(closes, today)
    snap = PM.snapshot(m["model"], ctx, gift, cues, now)
    snap["cue_labels"] = {k: [lab, pts] for k, (_, lab, pts) in CUES.items()}
    snap["stale_close"] = ctx.get("next_session") != str(today.date())
    snap["model"] = {"gap_model": m["model"].get("gap_model"), "range": m["model"].get("range"), "gap_fill": m["model"].get("gap_fill"),
                     "direction": m["model"].get("direction"), "split": m["model"].get("split"), "base_up": m["model"].get("base_up")}
    out = Path(site) / "data" / "premarket.json"
    out.write_text(json.dumps(snap, default=lambda x: None if isinstance(x, float) and not np.isfinite(x) else str(x), separators=(",", ":")))
    for line in snap["lines"]:
        print(" ", line)
    return snap


def keep(old: Path, site: Path, now: pd.Timestamp | None = None) -> bool:
    """Carry today's pre-market brief into a freshly built site. The brief is written straight to the published site by the morning job
    (marketlens-premarket.yml), so a full rebuild during the day would otherwise wipe it. Only a brief stamped today (IST) is kept, and
    never over one the new build made itself. Returns whether it was kept."""
    now = now or pd.Timestamp.now(tz=IST)
    old, dest = Path(old), Path(site) / "data" / "premarket.json"
    if dest.exists() or not old.exists():
        return False
    try:
        snap = json.loads(old.read_text())
    except (OSError, ValueError):
        return False
    today = now.tz_convert(IST).strftime("%Y-%m-%d")
    if not isinstance(snap, dict) or not str(snap.get("asof", "")).startswith(today):
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(old.read_text())
    print(f"kept today's pre-market brief ({snap['asof']})")
    return True
