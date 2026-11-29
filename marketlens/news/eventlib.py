"""News P5: the event library. What the market did, measured, after each kind of news: the labels (Claude Haiku, the Opus
audit where it exists, and the free student for everything after) say WHAT a story is; the warehouse says what FOLLOWED
(reactions.py). Nothing here is a model's opinion of the outcome.

For each kind of event on each instrument (and pooled over the stocks):
  n            events (one per kind, instrument and day: forty headlines about one RBI decision are one event)
  big          the share of events followed by an abnormal move over 1.5 typical days (|z| > 1.5); by chance about 13%
  vs_priced    the median size of the move against what options had priced for it (1.0 = exactly as priced)
  d_iv         the median change in front-month IV over the window (vol points)
  up           the share of events after which the instrument beat its usual (abnormal return > 0)
  follow       the share of moves that kept going over the next five sessions (continuation) rather than fading
  notable      big is above chance by more than two standard errors: this kind of news does move this instrument

Claude's own `view` (which way the TEXT points) is scored here too, against what followed: an honest check on whether
reading the headline tells you the direction. It is reported, never used to make a call.

Pure: tested in marketlens/tests/test_eventlib.py.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import reactions as RX
from .student import SURE

IMPORTANT = {"medium", "high", "critical"}
SKIP_TYPES = {"other", "opinion_explainer", "market_report"}
MACRO_TYPES = {"rbi_policy", "rbi_regulation_liquidity", "inflation_data", "growth_data", "budget_fiscal_tax", "government_policy",
               "election_politics", "geopolitics_conflict", "trade_tariffs", "fed_us_rates", "us_global_macro_data", "global_markets",
               "crude_energy", "gold_metals", "currency", "fund_flows", "monsoon_weather", "pandemic_health", "sebi_market_rules"}
BIG_Z = 1.5
CHANCE = 2 * (1 - 0.5 * (1 + math.erf(BIG_Z / math.sqrt(2))))         # P(|z| > 1.5) under a normal: 0.1336
MIN_N = 12
RANK = {"critical": 3, "high": 2, "medium": 1, "low": 0}


def load_labels(folder: Path) -> pd.DataFrame:
    """Every story's label: Opus where it audited, else Haiku, else the student; `by` says whose."""
    frames = []
    for name, by in (("labels_student.jsonl", "student"), ("labels_haiku.jsonl", "haiku"), ("labels_opus.jsonl", "opus")):
        p = Path(folder) / name
        if not p.exists():
            continue
        rows = []
        for line in p.read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            d["by"] = by
            rows.append(d)
        if rows:
            frames.append(pd.DataFrame(rows))
    if not frames:
        return pd.DataFrame(columns=["id"])
    return pd.concat(frames, ignore_index=True).drop_duplicates("id", keep="last").set_index("id")


def events(stories: pd.DataFrame, labels: pd.DataFrame, symbols: set[str]) -> pd.DataFrame:
    """The labelled stories that are events: relevant, not a market wrap or an opinion piece, of at least medium
    importance; each with the instruments it is about (macro news with no named instrument is about NIFTY), and one
    event per kind, instrument and day (the most important story of the cluster stands for it)."""
    if labels.empty:
        return pd.DataFrame(columns=["id", "ts", "ts_quality", "event_type", "symbol", "view", "surprise", "importance", "title"])
    st = stories.drop_duplicates("id").set_index("id")
    lab = labels[labels.index.isin(st.index)]
    if "conf" in lab:                                     # a student label it was unsure of is left out (Claude's have no conf)
        lab = lab[lab["conf"].isna() | (lab["conf"] >= SURE)]
    lab = lab[(lab["relevant"] == True) & (lab["market_report"] != True) & lab["importance"].isin(IMPORTANT)  # noqa: E712
              & ~lab["event_type"].isin(SKIP_TYPES)]
    rows = []
    for sid, r in lab.iterrows():
        s = st.loc[sid]
        tg = [t for t in (r.get("targets") or []) if isinstance(t, dict) and t.get("symbol") in symbols]
        if not tg and r["event_type"] in MACRO_TYPES and "NIFTY" in symbols:
            tg = [{"symbol": "NIFTY", "view": "unclear"}]
        for t in tg:
            rows.append({"id": sid, "ts": pd.Timestamp(s["ts"]), "ts_quality": s["ts_quality"], "event_type": r["event_type"],
                         "symbol": t["symbol"], "view": t.get("view", "unclear"), "surprise": r.get("surprise", "none"),
                         "importance": r["importance"], "title": s["title"], "by": r.get("by", "")})
    ev = pd.DataFrame(rows)
    if ev.empty:
        return ev
    ev["ts"] = pd.to_datetime(ev["ts"], utc=True)
    ev["day"] = ev["ts"].dt.tz_convert("Asia/Kolkata").dt.date
    ev["rank"] = ev["importance"].map(RANK)
    ev = ev.sort_values(["rank", "ts"], ascending=[False, True]).drop_duplicates(["event_type", "symbol", "day"]).sort_values("ts")
    return ev.drop(columns="rank").reset_index(drop=True)


def _stats(g: pd.DataFrame) -> dict | None:
    z = g["z"].dropna()
    if len(z) < MIN_N:
        return None
    big = float((z.abs() > BIG_Z).mean())
    se = math.sqrt(CHANCE * (1 - CHANCE) / len(z))
    ar = g["ar"].dropna()
    d5 = g.dropna(subset=["ar", "drift5"])
    d5 = d5[d5["ar"] != 0]
    out = {"n": int(len(z)), "big": big, "notable": bool(big - CHANCE > 2 * se), "up": float((ar > 0).mean()) if len(ar) else None,
           "vs_priced": float(g["vs_priced"].dropna().median()) if g["vs_priced"].notna().any() else None,
           "d_iv": float(g["d_iv"].dropna().median()) if "d_iv" in g and g["d_iv"].notna().any() else None,
           "follow": float((np.sign(d5["drift5"]) == np.sign(d5["ar"])).mean()) if len(d5) >= MIN_N else None,
           "first": str(g["base"].min()), "last": str(g["base"].max())}
    return out


def library(ev: pd.DataFrame, rx: pd.DataFrame, kinds: dict[str, str]) -> dict:
    """The table: every (event kind, instrument) with enough events, plus each kind pooled over the stocks, plus results
    split by whether the text read as a beat or a miss; and the score of the labels' own direction view."""
    if ev.empty or rx.empty:
        return {"groups": [], "view_score": None, "chance": CHANCE, "events": 0}
    m = rx.merge(ev[["id", "symbol", "event_type", "view", "surprise", "ts"]], on=["id", "symbol"], how="inner")
    groups = []
    for (et, sym), g in m.groupby(["event_type", "symbol"]):
        s = _stats(g)
        if s:
            groups.append({"event_type": et, "symbol": sym, **s})
    stocks = m[m["symbol"].map(lambda x: kinds.get(x) == "stock")]
    for et, g in stocks.groupby("event_type"):
        s = _stats(g)
        if s:
            groups.append({"event_type": et, "symbol": "STOCKS", **s})
    for sp, g in stocks[stocks["event_type"] == "results"].groupby("surprise"):
        if sp in ("positive", "negative"):
            s = _stats(g)
            if s:
                groups.append({"event_type": f"results_{'beat' if sp == 'positive' else 'miss'}", "symbol": "STOCKS", **s})
    # the labels' direction view against what followed (a text that points up: did the instrument beat its usual?)
    v = m[m["view"].isin(["up", "down"]) & m["ar"].notna() & (m["ar"] != 0)]
    def hit(df):
        return {"n": int(len(df)), "hit": float(((df["view"] == "up") == (df["ar"] > 0)).mean())} if len(df) >= MIN_N else None
    late = v[pd.to_datetime(v["ts"], utc=True) >= pd.Timestamp("2025-01-01", tz="UTC")]
    groups.sort(key=lambda r: (-r["notable"], -r["big"], -r["n"]))
    return {"groups": groups, "chance": CHANCE, "events": int(m["id"].nunique()),
            "view_score": {"all": hit(v), "since_2025": hit(late)}}


def today(ev: pd.DataFrame, lib: dict, days: int = 3, n: int = 12) -> list[dict]:
    """The latest labelled events, each with its kind's measured record on that instrument (or pooled over the stocks)."""
    if ev.empty:
        return []
    by = {(g["event_type"], g["symbol"]): g for g in lib.get("groups", [])}
    recent = ev[ev["ts"] >= ev["ts"].max() - pd.Timedelta(days=days)].sort_values("ts", ascending=False)
    out = []
    for r in recent.itertuples():
        rec = by.get((r.event_type, r.symbol)) or by.get((r.event_type, "STOCKS"))
        out.append({"date": str(r.day), "title": r.title, "event_type": r.event_type, "symbol": r.symbol, "importance": r.importance,
                    "view": r.view, "by": r.by, "record": {k: rec[k] for k in ("n", "big", "notable", "vs_priced", "d_iv", "up") if k in rec} if rec else None})
        if len(out) >= n:
            break
    return out


def build(stories: pd.DataFrame, labels: pd.DataFrame, panels: dict[str, pd.DataFrame], kinds: dict[str, str]) -> dict:
    ev = events(stories, labels, set(panels))
    if ev.empty:
        return {"groups": [], "today": [], "events": 0, "labelled": int(len(labels))}
    rx = RX.reactions(ev.drop_duplicates(["id", "symbol"]).groupby("id").agg(ts=("ts", "first"), ts_quality=("ts_quality", "first"),
                      targets=("symbol", list)).reset_index(), panels, kinds)
    lib = library(ev, rx, kinds)
    lib["today"] = today(ev, lib)
    lib["labelled"] = int(len(labels))
    lib["by"] = labels["by"].value_counts().to_dict() if "by" in labels else {}
    return lib
