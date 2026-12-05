"""Why it moved: for each of the day's biggest movers, the news behind the move, or, when there is none, what moved it.

The labelled news (eventlib's "today", the live cards) comes from the daily labelling run at 22:15 IST, after the site
build at 20:10, so on the night of a move its own stories are not labelled yet and the movers table said "no news" for
most of them (owner review, 4 Dec 2026: 5 of 6 movers). This fills the gap at build time:

  1. Split the move. A stock's day = its beta (beta_n, the panel's beta to NIFTY) x NIFTY's day + its own part. When the
     market part is most of it, that IS the reason, said in one line; no headline is needed for it.
  2. Search. Google News (the corpus's own query for the instrument) for headlines from the previous session's close to
     now that name it (the alias table, or the query's own name), one per story (word overlap, as live.py merges cards),
     those that give a cause ("after", "on", "as", "amid" ...) first, then the newest.
  3. Say so when nothing was found: "searched the news: no story" is information too (flows, a sector, an index rebalance).

Headlines only (title, outlet, time, link), never article text; nothing here reads prices beyond the public panels.
Direction is the day's own, already known: nothing here forecasts. Pure apart from `fetch`: tested in
marketlens/tests/test_news_why.py.
"""
from __future__ import annotations

import datetime as dt
import math
import re

import pandas as pd

from . import aliases as AL
from . import reactions as RX

TOP = 6                             # the movers the Today page lists (app.js: the six biggest by |change|)
BIG_Z = 1.5                         # and any other instrument whose own move is this many typical days
MARKET_SHARE = 0.6                  # the market's part at or above this share of the move: "moved with the market"
MAX_ITEMS = 3
SAME_STORY = 0.45                   # word overlap (Jaccard) at which two headlines are one story (as live.py)
CAUSE = re.compile(r"\b(after|on|as|amid|following|despite|due to|over|post|ahead of|on back of|led by|driven by)\b", re.I)
_STOP = {"the", "and", "for", "with", "from", "that", "this", "its", "are", "was", "has", "have", "share", "shares", "stock",
         "stocks", "price", "today", "india", "nse", "bse", "ltd", "limited"}
IST = "Asia/Kolkata"
# what makes a headline about the stock's move rather than the company's everyday life: the market's own words
MARKET = re.compile(r"\b(shares?|stocks?|scrip|rall(y|ies|ied)|surg\w*|soar\w*|jump\w*|zoom\w*|climb\w*|gain\w*|rise[sn]?|rose|fall\w*|fell|drop\w*|"
                    r"slump\w*|plunge\w*|tumble\w*|declin\w*|sink\w*|slide\w*|crash\w*|results?|profit|loss|revenue|earnings|q[1-4]|sales|"
                    r"volumes?|orders?|deal|stake|block|target|brokerage|upgrade\w*|downgrade\w*|rating|sebi|rbi|guidance|outlook|merger|"
                    r"acqui\w*|buyback|dividend|penalty|probe|raid|ban|approval|launch\w*|price hike|tariff|derivatives?|f&o|msci|index)\b", re.I)
# the stock's own price move described: the best answer to "why did it move" is a headline about that move
_MV = r"rall\w*|surg\w*|soar\w*|jump\w*|zoom\w*|climb\w*|gain\w*|rise[sn]?|rising|rose|fall\w*|fell|drop\w*|slump\w*|plunge\w*|tumble\w*|declin\w*|sink\w*|slide\w*|crash\w*"
MOVE = re.compile(rf"\b(shares?|stock|scrip)\b.{{0,40}}\b({_MV}|breather|hits?)\b|\b({_MV})\b.{{0,30}}(\bshares?\b|\bstock\b|%)", re.I)
# noise: lists of many stocks, advice columns, valuation bots, and word clashes with a company's name (ITC = input tax
# credit under GST, or the US International Trade Commission)
NOISE = re.compile(r"buy,? sell or hold|stocks to (watch|buy)|top (gainers|losers)|\d+ (other )?(large|mid|small)[- ]?caps?|"
                   r"multibagger|over ?valued|under ?valued|earnings call transcript|\((kose|nyse|nasdaq|lse|tse|hkex):|import ban|"
                   r"\bgst\b|input tax credit|tax ?guru|consumer (commission|forum|court)|christmas|festive|"
                   r"hotel|recipe|cricket|\bipl\b|bull call spread|bear put spread|strategy for|"
                   r"(share|stock) price (today|live)|live (share|stock) price|on nse/bse|price chart|quote page", re.I)
# quote pages ("BHEL Share Price Today - Bharat Heavy Electricals on NSE/BSE", 4 Dec 2026) say nothing about why it moved


def _f(x, d=4):
    return None if x is None or not isinstance(x, (int, float)) or not math.isfinite(x) else round(float(x), d)


def split_move(panel: pd.DataFrame, nifty: pd.Series | None, is_index: bool) -> dict | None:
    """The last session's move, its market part (beta x NIFTY) and its own part, and the own part in typical days."""
    p = RX.prepare(panel, nifty, is_index)
    c = p["close"].dropna()
    if len(c) < 2:
        return None
    d = c.index[-1]
    r = float(c.iat[-1] / c.iat[-2] - 1)
    if is_index or nifty is None:
        mkt = None
        own = r
    else:
        n = nifty.reindex(c.index)
        rn = float(n.iat[-1] / n.iat[-2] - 1) if pd.notna(n.iat[-1]) and pd.notna(n.iat[-2]) else None
        b = p["beta"].shift(1).iat[-1] if "beta" in p else 1.0
        b = float(b) if pd.notna(b) else 1.0
        mkt = b * rn if rn is not None else None
        own = r - mkt if mkt is not None else r
    sd = p["ar_sd"].iat[-1] if "ar_sd" in p else None
    z = own / sd if sd and pd.notna(sd) and sd > 0 else None
    return {"date": str(pd.Timestamp(d).date()), "chg": _f(r), "market": _f(mkt), "own": _f(own), "z": _f(z, 2),
            "beta": _f(b, 2) if mkt is not None else None}


def reason(m: dict) -> str:
    """'market' when the market's part is most of a stock's move (same sign, at least MARKET_SHARE of it), else 'own'."""
    r, mk = m.get("chg"), m.get("market")
    if mk is None or not r:
        return "own"
    return "market" if (mk * r > 0 and abs(mk) >= MARKET_SHARE * abs(r)) else "own"


def pick(symbols: dict[str, dict], top: int = TOP, big_z: float = BIG_Z) -> list[str]:
    """The movers to explain: the `top` biggest by |change| (as the Today page lists them), plus any whose own move is big."""
    ok = {s: m for s, m in symbols.items() if m and isinstance(m.get("chg"), (int, float))}
    first = sorted(ok, key=lambda s: -abs(ok[s]["chg"]))[:top]
    more = [s for s in ok if s not in first and isinstance(ok[s].get("z"), (int, float)) and abs(ok[s]["z"]) >= big_z]
    return first + sorted(more, key=lambda s: -abs(ok[s]["z"]))


def _words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if len(w) >= 3 and w not in _STOP}


def _names(symbol: str, query: str) -> list[str]:
    return [q.lower() for q in re.findall(r'"([^"]+)"', query or "")] or [symbol.lower()]


def choose(items: pd.DataFrame, symbol: str, query: str, since: pd.Timestamp, until: pd.Timestamp, is_index: bool,
           n: int = MAX_ITEMS) -> list[dict]:
    """The headlines that explain the move: in the window, naming the instrument (an index's own search is about it
    already), one per story, causes first, then newest."""
    if items is None or not len(items):
        return []
    df = items.copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df[(df["ts"] >= since) & (df["ts"] <= until)]
    if not is_index:
        names = _names(symbol, query)
        df = df[[symbol in AL.hits(t) or any(nm in t.lower() for nm in names) for t in df["title"].astype(str)]]
    if not len(df):
        return []
    df = df.assign(score=df["title"].astype(str).map(lambda t: score(t, symbol)))
    df = df[df["score"] > 0].sort_values(["score", "ts"], ascending=[False, False])
    kept, seen = [], []
    for r in df.itertuples():
        w = _words(str(r.title))
        if any(w and o and len(w & o) / len(w | o) >= SAME_STORY for o in seen):
            continue
        seen.append(w)
        kept.append({"t": str(r.title)[:300], "pub": str(getattr(r, "publisher", "") or "")[:60],
                     "ts": pd.Timestamp(r.ts).tz_convert(IST).strftime("%Y-%m-%d %H:%M"), "link": str(getattr(r, "link", "") or "")[:300]})
        if len(kept) >= n:
            break
    return kept


def score(title: str, symbol: str) -> int:
    """How well a headline could explain a move in `symbol`: the market's words (+2), the stock's own move described (+2) and a cause (+1), less noise (-4)
    and a list of several stocks (-2). Above 0 counts."""
    t = str(title)
    named = AL.hits(t)
    return (2 * bool(MARKET.search(t)) + 2 * bool(MOVE.search(t)) + bool(CAUSE.search(t)) - 4 * bool(NOISE.search(t))
            - 2 * (len([x for x in named if x != symbol]) >= 2))


def window(date: str, sessions: list) -> tuple[pd.Timestamp, pd.Timestamp]:
    """From the previous session's close (15:30 IST) to the end of the move's day: the news the move could answer to."""
    d = pd.Timestamp(date)
    prev = [s for s in sessions if pd.Timestamp(s) < d]
    p = pd.Timestamp(prev[-1]) if prev else d - pd.Timedelta(days=1)
    since = pd.Timestamp(f"{p.date()} 15:30", tz=IST).tz_convert("UTC")
    until = pd.Timestamp(f"{d.date()} 23:59", tz=IST).tz_convert("UTC")
    return since, until


def explain(panels: dict, kinds: dict, queries: dict, fetch, say=print, top: int = TOP) -> dict:
    """Every mover's split, reason and headlines. `fetch(symbol, query, a, b)` returns the search's stories (corpus
    shape); a failed search leaves that mover with searched False and the build goes on."""
    nifty = panels.get("NIFTY")
    nifty = nifty["close"] if nifty is not None and "close" in nifty else None
    moves = {}
    for s, p in panels.items():
        if s == "INDIAVIX" or p is None or "close" not in p:
            continue
        try:
            moves[s] = split_move(p, nifty, kinds.get(s) == "index")
        except Exception:                                        # noqa: BLE001 - one odd panel never stops the rest
            moves[s] = None
    rows = []
    for s in pick(moves, top=top):
        m = moves[s]
        is_index = kinds.get(s) == "index"
        sessions = list(panels[s]["close"].dropna().index[-5:])
        since, until = window(m["date"], sessions)
        q = queries.get(s, f'"{s}"')
        row = {"symbol": s, **m, "why": "index" if is_index else reason(m), "searched": False, "items": []}
        try:
            d0 = pd.Timestamp(m["date"]).date()
            got = fetch(s, q, d0 - dt.timedelta(days=2), d0 + dt.timedelta(days=1))
            row["items"] = choose(got, s, q, since, until, is_index)
            row["searched"] = True
        except Exception as e:                                   # noqa: BLE001
            say(f"  why it moved: {s} search failed ({type(e).__name__})")
        rows.append(row)
    return {"rows": rows, "asof": max((r["date"] for r in rows), default=None)}


def line(row: dict) -> str:
    """The plain sentence for a mover with no headline of its own."""
    if row.get("why") == "market" and row.get("market") is not None:
        return (f"moved with the market: NIFTY's day x its usual beta ({row.get('beta')}) is {row['market'] * 100:+.1f}% "
                f"of its {row['chg'] * 100:+.1f}%")
    if not row.get("searched"):
        return "the news search did not answer tonight"
    return "searched the news: no story on it — often flows, its sector, or an index or derivatives change"
