"""News P6: the live labeller. Every ten minutes, right after the desk's news digest (news.yml), the headlines of that
run are labelled by the student (the deep one once it has passed its gate, else the linear one) and each story that
is an event gets its card: what kind of news it is, on which instruments, and what that kind of news has done there,
measured (intel.py), with the most similar past headlines and what followed each.

The card says how big and how priced, not which way, unless a direction test passed (intel.py says how strictly).
Public headlines only: titles, links and the labels; no article text, no price, no account. Sent to the relay
(POST /news/intel/ingest), which validates its shape; the app reads it (GET /news/intel).

Pure apart from the student: tested in marketlens/tests/test_news_live.py.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import aliases as AL
from . import eventlib as EL
from . import intel as NI

MAX_CARDS = 40
HOURS = 36                         # headlines older than this are left to the nightly library
ANALOGS = 3


def stories_from_digest(path: Path) -> pd.DataFrame:
    """The digest run's headlines (archive.json: id, ts, title, link, source) as stories in the corpus's shape. A live
    headline has no search instrument, so the first instrument its text names stands in (NIFTY when none)."""
    d = json.loads(Path(path).read_text())
    rows = []
    for r in d.get("items") or []:
        if not isinstance(r, dict) or not r.get("id") or not r.get("title") or not r.get("ts"):
            continue
        title = " ".join(str(r["title"]).split())[:300]
        named = AL.hits(title)
        rows.append({"id": str(r["id"]), "ts": pd.Timestamp(r["ts"]).tz_convert("UTC") if pd.Timestamp(r["ts"]).tzinfo else pd.Timestamp(r["ts"], tz="UTC"),
                     "ts_quality": "exact", "source": "live", "kind": "headline", "symbol": named[0] if named else "NIFTY",
                     "title": title, "summary": "", "publisher": str(r.get("source") or "")[:40], "query": "", "link": str(r.get("link") or "")[:500]})
    cols = ["id", "ts", "ts_quality", "source", "kind", "symbol", "title", "summary", "publisher", "query", "link"]
    return pd.DataFrame(rows, columns=cols).drop_duplicates("id")


def stories_from_nse(nse, now: dt.datetime, symbols: set[str], say=print) -> pd.DataFrame:
    """Today's (and yesterday's) NSE corporate announcements for the universe's stocks, as stories: exact
    dissemination times and the filing's own summary, the same as the corpus keeps them (corpus.parse_nse drops the
    routine ones). A filing is the cleanest timing there is: the move after it is measured from its own moment.
    Any failure (NSE blocking, a changed answer) gives no filings and the headlines go on alone."""
    from . import corpus as NC
    ist = pd.Timestamp(now).tz_convert("Asia/Kolkata")
    frames = []
    for day in (ist.date() - dt.timedelta(days=1), ist.date()):
        try:
            frames.append(NC.fetch_nse(nse, day))
        except Exception as e:                                    # noqa: BLE001
            say(f"news-live: NSE filings for {day} not read ({type(e).__name__})")
    f = pd.concat([x for x in frames if len(x)], ignore_index=True) if any(len(x) for x in frames) else pd.DataFrame(columns=NC.COLS)
    f = f[f["symbol"].isin(symbols)].copy()
    if len(f):
        f["title"] = f["symbol"] + ": " + f["title"].astype(str)      # a filing's subject does not name the company
    return f.drop_duplicates("id")


class Analogs:
    """The most similar past headlines of the same kind (word and word-pair TF-IDF, cosine), with what followed."""
    def __init__(self, pool: list[dict]):
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
        except ImportError:                                       # without scikit-learn the cards have no analogues, nothing else changes
            pool = []
        self.pool = pool
        self.vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1, sublinear_tf=True) if pool else None
        self.X = self.vec.fit_transform([p["t"] for p in pool]) if pool else None
        self.by_kind = {}
        for i, p in enumerate(pool):
            self.by_kind.setdefault(p["k"], []).append(i)

    def find(self, title: str, kind: str, symbol: str, k: int = ANALOGS) -> list[dict]:
        idx = self.by_kind.get(kind) or []
        if not idx or self.vec is None:
            return []
        q = self.vec.transform([title])
        sims = (self.X[idx] @ q.T).toarray().ravel()
        same = np.array([self.pool[i]["s"] == symbol for i in idx], dtype=float)
        out, seen = [], set()
        for j in np.argsort(-(sims + 0.05 * same)):
            if sims[j] <= 0 or len(out) >= k:
                break
            p = self.pool[idx[j]]
            key = " ".join(p["t"].lower().split())[:80]
            if key in seen:                                       # the same headline from two outlets is one analogue
                continue
            seen.add(key)
            out.append({**p, "sim": round(float(sims[j]), 2)})
        return out


def _record(intel: dict, kind: str, sym: str, kinds: dict, view: str = "unclear") -> tuple[dict | None, str]:
    """The closest record with enough cases: this kind on this instrument read the same way (positive / negative),
    then the same read pooled over the stocks, then the kind on this instrument whatever the read, then pooled."""
    g = intel.get("groups", {})
    stock = kinds.get(sym, "stock") == "stock"
    tries = []
    if view in ("up", "down"):
        tries += [(f"{kind}|{sym}|{view}", "this instrument, read the same way")]
        if stock:
            tries += [(f"{kind}|STOCKS|{view}", "all stocks, read the same way")]
    tries += [(f"{kind}|{sym}", "this instrument")]
    if stock:
        tries += [(f"{kind}|STOCKS", "all stocks pooled")]
    for key, scope in tries:
        if key in g:
            return g[key], scope
    return None, ""


def cards(labels: list[dict], stories: pd.DataFrame, intel: dict, kinds: dict, now: dt.datetime | None = None) -> dict:
    """The live cards: one per story that is an event (relevant, not a market wrap or an opinion, at least medium
    importance), newest first, each with its instruments' records and its closest past headlines."""
    now = now or dt.datetime.now(dt.timezone.utc)
    st = stories.set_index("id")
    symbols = set(kinds) or set(AL.ALIASES)
    an = Analogs(intel.get("pool") or [])
    model = intel.get("model") or {}
    out = []
    for lab in labels:
        sid = lab.get("id")
        if sid not in st.index:
            continue
        s = st.loc[sid]
        ts = pd.Timestamp(s["ts"])
        if (pd.Timestamp(now) - ts) > pd.Timedelta(hours=HOURS):
            continue
        k = lab.get("event_type")
        if not lab.get("relevant") or lab.get("market_report") or lab.get("importance") not in EL.IMPORTANT or k in EL.SKIP_TYPES:
            continue
        tg = [t for t in (lab.get("targets") or []) if isinstance(t, dict) and t.get("symbol") in symbols]
        if not tg and k in EL.MACRO_TYPES:
            tg = [{"symbol": "NIFTY", "view": "unclear"}]
        on = []
        for t in tg[:3]:
            view = t.get("view", "unclear")
            rec, scope = _record(intel, k, t["symbol"], kinds, view)
            row = {"symbol": t["symbol"], "view": view, "scope": scope}
            if rec:
                row.update({x: rec[x] for x in ("n", "big", "chance", "move_med", "move_p80", "beat_priced", "vs_priced", "d_iv", "d_rr",
                                                 "flows", "follow", "spill", "clean", "notable", "scheduled", "direction", "day", "next5")
                            if rec.get(x) is not None})
            pb = NI.p_big(model, {"event_type": k, "symbol": t["symbol"], "importance": lab.get("importance"),
                                  "scheduled": lab.get("scheduled"), "surprise": lab.get("surprise"), "exact": True})
            if pb is not None:
                row["p_big"] = round(pb, 3)
            on.append(row)
        known = [o for o in on if o.get("n")]
        on = known or on[:1]                                      # instruments with no record are left out when others have one
        if not on:
            continue
        out.append({"id": sid, "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"), "title": s["title"][:220], "link": s.get("link", ""),
                    "source": s.get("publisher", ""),
                    "label": {"kind": k, "importance": lab.get("importance"), "scheduled": bool(lab.get("scheduled")),
                              "surprise": lab.get("surprise", "none"), "conf": lab.get("conf"), "sure": bool(lab.get("sure", False)),
                              "very_sure": bool(lab.get("very_sure", False))},
                    "on": on, "like": an.find(s["title"], k, on[0]["symbol"])})
    out = merge_same_story(out)
    out.sort(key=lambda c: c["ts"], reverse=True)
    m = intel.get("model") or {}
    return {"v": 1, "asof": pd.Timestamp(now).strftime("%Y-%m-%dT%H:%M:%SZ"), "big_z": intel.get("big_z", EL.BIG_Z),
            "chance": intel.get("chance", EL.CHANCE), "model": {"used": bool(m.get("use")), "test": {x: (m.get("test") or {}).get(x) for x in ("n", "auc", "skill", "from")}} if m else None,
            "cards": out[:MAX_CARDS]}


_STOP = {"the", "and", "for", "with", "from", "that", "this", "after", "over", "into", "its", "are", "was", "has", "have",
         "will", "says", "said", "amid", "new", "more", "than", "what", "how", "why", "today", "india", "indian"}
SAME_STORY = 0.45                  # word overlap (Jaccard) at which two headlines are one story told twice
SAME_STORY_HOURS = 12


def _words(title: str) -> set[str]:
    import re
    return {w for w in re.findall(r"[a-z0-9]+", title.lower()) if len(w) >= 3 and w not in _STOP}


def merge_same_story(cards_: list[dict]) -> list[dict]:
    """One card per story: cards of the same kind on the same first instrument, within SAME_STORY_HOURS, whose headlines
    share most of their words are one story from several outlets. The first report keeps the card (its time is when
    the news was out); the others become its count of outlets."""
    kept: list[dict] = []
    for c in sorted(cards_, key=lambda c: c["ts"]):
        w = _words(c["title"])
        k, sym, t = c["label"]["kind"], (c["on"][0]["symbol"] if c["on"] else ""), pd.Timestamp(c["ts"])
        twin = None
        for o in kept:
            if o["label"]["kind"] != k or (o["on"][0]["symbol"] if o["on"] else "") != sym:
                continue
            if (t - pd.Timestamp(o["ts"])) > pd.Timedelta(hours=SAME_STORY_HOURS):
                continue
            ow = o["_w"]
            if w and ow and len(w & ow) / len(w | ow) >= SAME_STORY:
                twin = o
                break
        if twin is None:
            kept.append({**c, "_w": w, "outlets": 1})
        else:
            twin["outlets"] += 1
            twin["_w"] = twin["_w"] | w
    return [{x: v for x, v in c.items() if x != "_w"} for c in kept]


def push(payload: dict, live_url: str, token: str, opener=None, timeout: float = 30.0) -> dict:
    """POST the cards to the relay (/news/intel/ingest) with the ingest key: https only, a redirect is refused (the key
    would follow it), and the key is never in an error."""
    import urllib.error
    import urllib.request
    from quantdesk.paperlink.relay import base_of

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    if not token:
        raise ValueError("no ingest token")
    body = json.dumps(payload, allow_nan=False, ensure_ascii=False).encode()
    req = urllib.request.Request(base_of(live_url) + "/news/intel/ingest", data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Authorization": "Bearer " + token, "User-Agent": "marketlens-news-live"})
    open_ = opener or urllib.request.build_opener(NoRedirect).open
    try:
        with open_(req, timeout=timeout) as r:
            return json.loads(r.read(65536) or b"{}")
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"the relay refused the news cards: HTTP {e.code}") from None
    except Exception as e:                                           # noqa: BLE001
        raise RuntimeError(f"the news cards could not be sent: {type(e).__name__}") from None


def kinds_of_universe() -> dict:
    from ..universe import INDICES, STOCKS
    return {**{i.symbol: "index" for i in INDICES}, "INDIAVIX": "vix", **{s.symbol: "stock" for s in STOCKS}}
