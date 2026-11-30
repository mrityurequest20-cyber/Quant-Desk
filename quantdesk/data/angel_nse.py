"""Angel One for the NSE and BSE segments: the second live source behind Kite (owner, 30 Nov 2026: "we should be using
Angel One ... wherever we are finding difficulties"), in place of Kotak's poller, which Kotak's rate limits starved.

Built from Angel One's PUBLIC instrument master (OpenAPIScripMaster.json, no login), under the desk's own names so a
price from Angel One lands on the same row as Kite's (kite_universe.future_name / option_name):

  * the index spots: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, INDIAVIX (NSE), SENSEX, BANKEX (BSE)        segment idx
  * the cash price of every NSE F&O stock (`<NAME>-EQ` on NSE)                                          segment eq
  * futures: the near month of every F&O underlying as `<NAME>-FUT`; the four NSE indices' next and far
    months as `<NAME>-FUT-<expiry>` (the Kotak universe's rule)                                         segment fut
  * option contracts, for the feed to window around the money: the nearest two expiries of each index
    (INDEX_STEPS strikes a side) and the nearest expiry of each F&O stock (STOCK_STEPS a side)          segment opt

The strike comes from the contract's own trading symbol (NIFTY01DEC2625800CE), which states it in rupees; the
master's `strike` column is a scaled copy and only a fallback. Market data only: this module reads a public file.
"""
from __future__ import annotations

import datetime as dt
import re

from .angel_feed import _expiry
from .kite_universe import future_name, option_name

# desk name -> (exchange, names the master may give the index, upper-cased); the mapping check reports any not found
INDICES = {
    "NIFTY": ("NSE", ("NIFTY 50", "NIFTY")),
    "BANKNIFTY": ("NSE", ("NIFTY BANK", "BANKNIFTY")),
    "FINNIFTY": ("NSE", ("NIFTY FIN SERVICE", "FINNIFTY", "NIFTY FINANCIAL SERVICES")),
    "MIDCPNIFTY": ("NSE", ("NIFTY MID SELECT", "MIDCPNIFTY", "NIFTY MIDCAP SELECT")),
    "INDIAVIX": ("NSE", ("INDIA VIX", "INDIAVIX")),
    "SENSEX": ("BSE", ("SENSEX", "S&P BSE SENSEX", "BSE SENSEX")),
    "BANKEX": ("BSE", ("BANKEX", "S&P BSE BANKEX", "BSE BANKEX")),
}
CHAIN_INDICES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX")
FUT_INDICES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
FUT_MONTHS = 3
INDEX_EXPIRIES = 2
INDEX_STEPS = 10
STOCK_STEPS = 3
DERIV = {"NFO", "BFO"}
SIDE = re.compile(r"(CE|PE)$")
NAME = re.compile(r"^[A-Z0-9&_-]{1,24}$")


def _strike(sym: str, name: str, raw) -> float | None:
    """The strike in rupees from the trading symbol NAME + DDMONYY + STRIKE + CE/PE; the master's scaled column (paise) if the symbol is not in that shape."""
    s = str(sym).upper()
    if s.startswith(name) and SIDE.search(s):
        mid = s[len(name):-2]
        if len(mid) > 7 and re.fullmatch(r"\d{2}[A-Z]{3}\d{2}", mid[:7]):
            try:
                return float(mid[7:])
            except ValueError:
                pass
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    return v / 100.0 if v > 0 else None


def build(rows, today: dt.date) -> dict:
    """{"quotes": {desk name: {exch, token, s, e?, under}}, "options": [{under, exch, token, expiry, strike, side, steps}], "missing": [desk names]}.
    Names only, no price; an underlying the master does not list skips only itself."""
    rows = rows if isinstance(rows, list) else []
    quotes: dict[str, dict] = {}
    missing: list[str] = []
    # the index spots
    idx = {}
    for r in rows:
        if isinstance(r, dict) and str(r.get("instrumenttype") or "").upper() == "AMXIDX" and str(r.get("token") or "").isdigit():
            for key in (str(r.get("name") or "").strip().upper(), str(r.get("symbol") or "").strip().upper()):
                idx.setdefault((r.get("exch_seg"), key), str(r["token"]))
    for desk, (ex, names) in INDICES.items():
        tok = next((idx[(ex, n)] for n in names if (ex, n) in idx), None)
        if tok:
            quotes[desk] = {"exch": ex, "token": tok, "s": "idx", "under": desk}
        else:
            missing.append(desk)
    # the derivatives
    futs: dict[str, list] = {}
    opts: dict[tuple, list] = {}
    for r in rows:
        if not isinstance(r, dict) or r.get("exch_seg") not in DERIV:
            continue
        kind, name, tok, e = str(r.get("instrumenttype") or "").upper(), str(r.get("name") or "").strip().upper(), str(r.get("token") or "").strip(), _expiry(r.get("expiry"))
        if not (NAME.match(name) and tok.isdigit() and e and e >= today):
            continue
        if kind in ("FUTIDX", "FUTSTK"):
            futs.setdefault(name, []).append({"exch": r["exch_seg"], "token": tok, "expiry": e, "index": kind == "FUTIDX"})
        elif kind in ("OPTIDX", "OPTSTK"):
            m = SIDE.search(str(r.get("symbol") or "").upper())
            k = _strike(r.get("symbol") or "", name, r.get("strike"))
            if m and k:
                opts.setdefault((name, kind == "OPTIDX"), []).append({"under": name, "exch": r["exch_seg"], "token": tok, "expiry": e, "strike": k, "side": m.group(1)})
    stocks = sorted(n for n, fs in futs.items() if not any(f["index"] for f in fs))
    for name, fs in sorted(futs.items()):
        fs.sort(key=lambda f: f["expiry"])
        keep = fs[:FUT_MONTHS] if name in FUT_INDICES else fs[:1]
        for i, f in enumerate(keep):
            desk = f"{name}-FUT" if i == 0 else future_name(name, f["expiry"])
            quotes[desk] = {"exch": f["exch"], "token": f["token"], "s": "fut", "e": f["expiry"].isoformat(), "under": name}
    # the F&O stocks' cash prices
    cash = {}
    for r in rows:
        if isinstance(r, dict) and r.get("exch_seg") == "NSE" and str(r.get("symbol") or "").upper().endswith("-EQ") and str(r.get("token") or "").isdigit():
            cash[str(r["symbol"]).upper()[:-3]] = str(r["token"])
    for s in stocks:
        if s in cash:
            quotes[s] = {"exch": "NSE", "token": cash[s], "s": "eq", "under": s}
        else:
            missing.append(s)
    # the option contracts the feed windows around the money
    options = []
    for (name, is_idx), rs in sorted(opts.items()):
        if is_idx and name not in CHAIN_INDICES:
            continue
        exps = sorted({r["expiry"] for r in rs})[: INDEX_EXPIRIES if is_idx else 1]
        steps = INDEX_STEPS if is_idx else STOCK_STEPS
        options += [{**r, "steps": steps, "index": is_idx} for r in rs if r["expiry"] in exps]
    return {"quotes": quotes, "options": options, "missing": missing, "stocks": len(stocks)}


def window(options: list[dict], px: dict[str, float]) -> dict[tuple, dict]:
    """{(exch, token): {name, under, expiry}}: each underlying's option contracts within its `steps` strikes of the price. An underlying with no price yet has none."""
    by: dict[tuple, list] = {}
    for o in options:
        by.setdefault((o["under"], o["expiry"]), []).append(o)
    out = {}
    for (u, e), rs in by.items():
        p = px.get(u)
        if not p:
            continue
        strikes = sorted({r["strike"] for r in rs})
        atm = min(range(len(strikes)), key=lambda i: abs(strikes[i] - p))
        steps = rs[0]["steps"]
        keep = set(strikes[max(0, atm - steps): atm + steps + 1])
        for r in rs:
            if r["strike"] in keep:
                out[(r["exch"], r["token"])] = {"name": option_name(u, e, r["strike"], r["side"]), "under": u, "index": r["index"]}
    return out


def check(rows, today: dt.date) -> dict:
    """The mapping check, from the public master alone (no login, no price): how many desk names map, which do not, and the option window's size at a nominal price."""
    u = build(rows, today)
    q = u["quotes"]
    seg = {}
    for v in q.values():
        seg[v["s"]] = seg.get(v["s"], 0) + 1
    idx_found = {k: q[k]["token"] for k in INDICES if k in q}
    chains = sorted({(o["under"], o["expiry"].isoformat()) for o in u["options"] if o["index"]})
    per = {}
    for o in u["options"]:
        per.setdefault((o["under"], o["expiry"]), set()).add(o["strike"])
    width = {f"{k[0]} {k[1].isoformat()}": len(v) for k, v in sorted(per.items()) if k[0] in CHAIN_INDICES}
    return {"day": today.isoformat(), "quotes": len(q), "by_segment": seg, "indices": idx_found, "stocks": u["stocks"],
            "missing": u["missing"][:40], "missing_n": len(u["missing"]), "index_chains": chains, "strikes_listed": width,
            "option_contracts": len(u["options"]), "sample_names": sorted(q)[:12]}


# ---------------------------------------------------------------------------------------------------------------- the poller

NSE_SESSION = (dt.time(9, 0), dt.time(15, 31))                 # pre-open to the close
COLD_CALLS = 8                                                  # stock-option calls per cycle, in rotation behind the prices
RECENTRE_S = 1800
BATCH = 50
SEG_FIRST = {"idx": 0, "fut": 1, "eq": 2}                       # what is asked for first in a cycle: the spots, then futures, then stocks


class NSEFeed:
    """Angel One's quotes for the NSE/BSE universe, in two tiers so the prices people watch stay fresh under the one rate limit the
    whole Angel feed shares (AngelData's Limiter): every cycle the spots, futures, F&O stock prices and the index option windows;
    then up to COLD_CALLS calls of the stock option windows, in rotation. One exchange per call, so a token is read in its own
    exchange. Display only: it hands quotes to the same pusher as the currency feed, never anything else."""

    def __init__(self, api, universe: dict, pusher, now):
        self.api, self.pusher, self.now = api, pusher, now
        self.q = universe["quotes"]
        self.options = universe["options"]
        self.by = {(v["exch"], v["token"]): (n, v) for n, v in self.q.items()}
        self.win: dict[tuple, dict] = {}
        self.centred_at = -1e18
        self.px: dict[str, float] = {}
        self.cursor = 0
        self.last: dict[str, dict] = {}
        self.stats = {"nse_cycles": 0, "nse_calls": 0, "nse_quotes": 0, "nse_pushed": 0, "nse_errors": 0, "nse_window": 0}

    def in_session(self) -> bool:
        t = self.now()
        return t.weekday() < 5 and NSE_SESSION[0] <= t.time() <= NSE_SESSION[1]

    def _batches(self, keys: list[tuple]) -> list[tuple[str, list[str]]]:
        by: dict[str, list[str]] = {}
        for ex, tok in keys:
            by.setdefault(ex, []).append(tok)
        return [(ex, toks[i:i + BATCH]) for ex, toks in by.items() for i in range(0, len(toks), BATCH)]

    def _ask(self, ex: str, toks: list[str]) -> None:
        from .angel_feed import Blocked, Refused, parse_quote
        try:
            obj = self.api.quote(toks, exch=ex)
            self.stats["nse_calls"] += 1
        except (Blocked, Refused):
            raise
        except Exception:                                             # noqa: BLE001 - a bad answer costs one call
            self.stats["nse_errors"] += 1
            return
        got, _ = parse_quote(obj)
        for tok, quote in got.items():
            hit = self.by.get((ex, tok))
            if hit:
                name, meta = hit
                if meta["s"] in ("idx", "eq"):
                    self.px[meta["under"]] = quote["ltp"]
                elif meta["s"] == "fut" and name.endswith("-FUT") and meta["under"] not in self.px:
                    self.px[meta["under"]] = quote["ltp"]
                q = {**quote, "s": meta["s"], **({"e": meta["e"]} if "e" in meta else {})}
            elif (ex, tok) in self.win:
                name, q = self.win[(ex, tok)]["name"], {**quote, "s": "opt"}
            else:
                continue
            self.stats["nse_quotes"] += 1
            key = {k: v for k, v in q.items() if k != "t"}
            if self.last.get(name) == key:
                continue                                              # unchanged: no push, so a quiet instrument shows its age
            self.last[name] = key
            self.pusher.update(name, q)
            self.stats["nse_pushed"] += 1

    def cycle(self) -> None:
        if not self.in_session():
            return
        if self.px and (not self.win or self.now().timestamp() - self.centred_at >= RECENTRE_S):
            self.win = window(self.options, self.px)
            self.centred_at = self.now().timestamp()
            self.stats["nse_window"] = len(self.win)
        quotes = sorted(self.by, key=lambda k: (SEG_FIRST.get(self.by[k][1]["s"], 9), k))
        hot = quotes + [k for k, v in self.win.items() if v["index"]]
        cold = [k for k, v in sorted(self.win.items()) if not v["index"]]
        for ex, toks in self._batches(hot):
            self._ask(ex, toks)
        cb = self._batches(cold)
        if cb:
            for i in range(min(COLD_CALLS, len(cb))):
                ex, toks = cb[(self.cursor + i) % len(cb)]
                self._ask(ex, toks)
            self.cursor = (self.cursor + COLD_CALLS) % len(cb)
        self.stats["nse_cycles"] += 1
