"""The Angel One feed: currency futures, every five seconds, to the private live relay (docs/FEEDS.md); since 30 Nov 2026, with `nse`,
the NSE/BSE segments too, as the second source behind Kite in place of Kotak's poller (angel_nse.py).

The owner's split of 13 Nov 2026: Kite carries indices, stocks and options; Fyers carries MCX; **Angel One carries
currency**; Kotak stands behind everything. The relay's `feeds.routes` puts Angel One first for currency (`cds`); this
only pushes, under the desk's own names (`USDINR-CDS`, as the Kite recorder names them) and with the feed code `a`.

What it reads, with the day's session (deploy/angel_autologin.py) and SmartAPI's documented calls only:
  * Angel One's public instrument master (OpenAPIScripMaster.json), once at the start, for the nearest unexpired
    future (FUTCUR on CDS) of every currency pair: Kite's rule (kite_universe._near_futures);
  * the quote API in FULL mode (POST /rest/secure/angelbroking/market/v1/quote, 50 tokens a call), every cycle: last
    price, volume, open interest, percent change, and five levels of depth a side, all in one answer.

Our own rate cap is 2 calls a second and 40 a minute, far under SmartAPI's. A 429 stops the feed for the day; a refused
session (401, 403, or an AG8001/AG8002 "invalid/expired token" answer) stops it too.

DISPLAY ONLY, like the other feeds: nothing is written to disk by this module (the CLI may wrap its pusher in a tape, quantdesk/data/tape.py, audit K-20,
which the workflow encrypts), and no order, position, holding, funds or profile
endpoint is named in this file (a test checks). The session token and the API key are never printed or logged.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .fyers_feed import Limiter
from .live_push import book_from_tick

ROOT = "https://apiconnect.angelone.in"
QUOTE_PATH = "/rest/secure/angelbroking/market/v1/quote"
MASTER = "https://margincalculator.angelone.in/OpenAPI_File/files/OpenAPIScripMaster.json"
HOSTS = {"apiconnect.angelone.in", "margincalculator.angelone.in"}
BATCH = 50
INTERVAL_S = 5.0
PER_SECOND, PER_MINUTE = 3, 60
OPT_STEPS = 8                                                   # option strikes either side of the money, per pair
RECENTRE_S = 1800                                               # the option window follows the price every half hour
TIMEOUT_S = 10.0
SESSION = (dt.time(8, 59), dt.time(17, 5))                     # currency trades 09:00 to 17:00
AUTHORITY_ENDS = dt.date(2027, 12, 31)                          # docs/AUTONOMY.md
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
CURRENCY = re.compile(r"^[A-Z]{6}$")
REFUSED_CODES = {"AG8001", "AG8002", "AG8003"}                  # invalid, expired, missing token
EXCHANGES = {"CDS", "NSE", "NFO", "BSE", "BFO"}                 # currency, and since 30 Nov 2026 the NSE/BSE segments (angel_nse.py)
MAX_BLOCKS = 3                                                  # rate refusals in a day before the feed stops: each one halves the per-minute budget first
BACKOFF_S = 60.0


class Blocked(Exception):
    """HTTP 429: the feed stops for the day."""


class Refused(Exception):
    """The session was refused: today's login is not valid. The feed stops."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _headers(api_key: str, jwt: str) -> dict:
    return {"Content-Type": "application/json", "Accept": "application/json", "X-UserType": "USER", "X-SourceID": "WEB",
            "X-ClientLocalIP": "127.0.0.1", "X-ClientPublicIP": "127.0.0.1", "X-MACAddress": "00:00:00:00:00:00",
            "X-PrivateKey": api_key, "Authorization": "Bearer " + jwt, "User-Agent": "quantdesk-angel-data"}


class AngelData:
    """POST the quote API with the day's session. Nothing else is ever asked for."""

    def __init__(self, api_key: str, jwt: str, opener=None, limiter: Limiter | None = None):
        if not api_key or not jwt:
            raise ValueError("no Angel One API key or session")
        self._h = _headers(api_key, jwt)
        self._open = opener or urllib.request.build_opener(_NoRedirect).open
        self.limiter = limiter or Limiter(PER_SECOND, PER_MINUTE)
        self.calls = 0

    def quote(self, tokens: list[str], exch: str = "CDS") -> dict:
        if exch not in EXCHANGES:
            raise ValueError("not an exchange this feed reads")
        self.limiter.wait()
        self.calls += 1
        req = urllib.request.Request(ROOT + QUOTE_PATH, data=json.dumps({"mode": "FULL", "exchangeTokens": {exch: list(tokens)}}).encode(),
                                     method="POST", headers=self._h)
        try:
            with self._open(req, timeout=TIMEOUT_S) as r:
                raw = r.read(4 << 20)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise Blocked() from None
            if e.code in (401, 403):
                raise Refused() from None
            raise
        obj = json.loads(raw or b"{}")
        if isinstance(obj, dict) and str(obj.get("errorcode") or "") in REFUSED_CODES:
            raise Refused()
        return obj if isinstance(obj, dict) else {}


# ---------------------------------------------------------------------------------------------------------------- the contracts

def _expiry(s) -> dt.date | None:
    try:
        return dt.datetime.strptime(str(s).strip().upper(), "%d%b%Y").date()        # 26NOV2026
    except ValueError:
        return None


def parse_master(rows) -> list[dict]:
    """Currency futures (FUTCUR on CDS) from the instrument master: [{under, expiry, token, symbol}]."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or r.get("exch_seg") != "CDS" or r.get("instrumenttype") != "FUTCUR":
            continue
        name, token, e = str(r.get("name") or "").strip().upper(), str(r.get("token") or "").strip(), _expiry(r.get("expiry"))
        if CURRENCY.match(name) and token.isdigit() and e:
            out.append({"under": name, "expiry": e, "token": token, "symbol": str(r.get("symbol") or "")[:40]})
    return out


def parse_options(rows) -> list[dict]:
    """Currency options (OPTCUR on CDS): [{under, expiry, token, raw, side}]. `raw` is the master's strike as stored; its scale is worked out per pair (strike_scale)."""
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or r.get("exch_seg") != "CDS" or r.get("instrumenttype") != "OPTCUR":
            continue
        name, token, e, sym = str(r.get("name") or "").strip().upper(), str(r.get("token") or "").strip(), _expiry(r.get("expiry")), str(r.get("symbol") or "").upper()
        side = sym[-2:] if sym.endswith(("CE", "PE")) else None
        try:
            raw = float(r.get("strike"))
        except (TypeError, ValueError):
            continue
        if CURRENCY.match(name) and token.isdigit() and e and side and raw > 0:
            out.append({"under": name, "expiry": e, "token": token, "raw": raw, "side": side})
    return out


def strike_scale(raws: list[float]) -> float | None:
    """The factor the master's strikes are stored at, worked out from the data: the one (of the usual 1, 100, ..., 10^7) that puts the pair's median strike between 10 and 500
    rupees, where every quoted rupee pair lives (JPYINR is quoted per 100 yen). None when no factor or more than one fits."""
    if not raws:
        return None
    med = sorted(raws)[len(raws) // 2]
    fits = [f for f in (1.0, 100.0, 1e3, 1e4, 1e5, 1e6, 1e7) if 10 <= med / f <= 500]
    return fits[0] if len(fits) == 1 else None


def near_futures(contracts: list[dict], today: dt.date) -> dict[str, dict]:
    """{desk name: contract}: the nearest unexpired future of each currency pair, the same rule as Kite's."""
    best: dict[str, dict] = {}
    for c in contracts:
        if c["expiry"] >= today and (c["under"] not in best or c["expiry"] < best[c["under"]]["expiry"]):
            best[c["under"]] = c
    return {f"{u}-CDS": c for u, c in sorted(best.items())}


def load_master(opener=None) -> list:
    u = urllib.parse.urlsplit(MASTER)
    if u.scheme != "https" or u.hostname not in HOSTS:
        raise ValueError("not Angel One's host")
    with (opener or urllib.request.build_opener(_NoRedirect).open)(urllib.request.Request(MASTER, headers={"User-Agent": "quantdesk-angel-data"}), timeout=120) as r:
        return json.loads(r.read(256 << 20))


def load_contracts(opener=None) -> list[dict]:
    return parse_master(load_master(opener))


# ---------------------------------------------------------------------------------------------------------------- the prices

def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _ist(s) -> str | None:
    try:
        return dt.datetime.strptime(str(s).strip(), "%d-%b-%Y %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")      # 13-Nov-2026 10:46:10
    except ValueError:
        return None


def parse_quote(obj: dict) -> tuple[dict[str, dict], list[str]]:
    """{token: display quote with its book} from a FULL quote answer ({"status": true, "data": {"fetched": [...]}}), and the key names of anything it could not read (never a value)."""
    data = obj.get("data")
    rows = data.get("fetched") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return {}, [f"quote: no data.fetched list (keys {sorted(obj)[:12]}, status {obj.get('status')!r}, errorcode {re.sub(r'[^A-Za-z0-9]', '', str(obj.get('errorcode') or ''))[:12]!r})"]
    out, odd = {}, []
    for r in rows:
        if not isinstance(r, dict) or not str(r.get("symbolToken") or ""):
            odd.append(f"quote: a row without symbolToken (keys {sorted(r)[:16] if isinstance(r, dict) else type(r).__name__})")
            continue
        q = {"ltp": _num(r.get("ltp")), "vol": _num(r.get("tradeVolume")), "oi": _num(r.get("opnInterest")), "chg": _num(r.get("percentChange"))}
        q = {k: v for k, v in q.items() if v is not None}
        if not q.get("ltp"):
            if "ltp" not in r:
                odd.append(f"quote: no 'ltp' (keys {sorted(r)[:20]})")
            continue
        if isinstance(r.get("depth"), dict):
            q.update(book_from_tick({"depth": r["depth"]}))          # SmartAPI's depth is Kite's shape: {"buy": [{price, quantity, orders}], "sell": [...]}
        elif "depth" not in r:
            odd.append(f"quote: no 'depth' (keys {sorted(r)[:20]})")
        t = _ist(r.get("exchFeedTime") or r.get("exchTradeTime"))
        if t:
            q["t"] = t
        out[str(r["symbolToken"])] = q
    return out, odd


_MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def option_name(u: str, expiry: dt.date, strike: float, side: str) -> str:
    """The desk's one name for an option (kite_universe.option_name): USDINR20NOV2684.25PE."""
    k = round(float(strike), 4)
    k = int(k) if k.is_integer() else k
    return f"{u}{expiry.day:02d}{_MON[expiry.month - 1]}{expiry.year % 100:02d}{k}{side}"


def option_window(options: list[dict], futures_px: dict[str, float], today: dt.date, steps: int = OPT_STEPS) -> tuple[dict[str, str], list[str]]:
    """{token: desk option name}: for each pair with a future price, its nearest option expiry, `steps` strikes either side of the money. And notes (never a price)."""
    out, notes = {}, []
    by: dict[str, list[dict]] = {}
    for o in options:
        by.setdefault(o["under"], []).append(o)
    for u, rows in sorted(by.items()):
        px = futures_px.get(u)
        scale = strike_scale([r["raw"] for r in rows])
        if not px or scale is None:
            notes.append(f"{u} options: {'no future price to centre on' if not px else 'the strike scale in the instrument master is not clear'}")
            continue
        live = [r for r in rows if r["expiry"] >= today]
        if not live:
            continue
        exp = min(r["expiry"] for r in live)
        rows_e = [r for r in live if r["expiry"] == exp]
        strikes = sorted({round(r["raw"] / scale, 4) for r in rows_e})
        atm = min(range(len(strikes)), key=lambda i: abs(strikes[i] - px))
        keep = set(strikes[max(0, atm - steps): atm + steps + 1])
        for r in rows_e:
            k = round(r["raw"] / scale, 4)
            if k in keep:
                out[r["token"]] = option_name(u, exp, k, r["side"])
    return out, notes


class AngelFeed:
    def __init__(self, api: AngelData, names: dict[str, dict], pusher, now=lambda: dt.datetime.now(IST), options: list[dict] | None = None):
        self.api, self.names, self.pusher, self.now = api, names, pusher, now
        self.by_token = {c["token"]: n for n, c in names.items()}
        self.options = list(options or [])                            # the pairs' option contracts (parse_options); their window is chosen from the futures' prices
        self.opt_tokens: dict[str, str] = {}
        self.centred_at = -1e18
        self.px: dict[str, float] = {}
        self.last: dict[str, dict] = {}
        self.stats = {"cycles": 0, "calls": 0, "quotes": 0, "pushed": 0, "books": 0, "errors": 0, "shape": []}

    def cycle(self) -> int:
        if self.options and self.px and (not self.opt_tokens or self.now().timestamp() - self.centred_at >= RECENTRE_S):
            self.opt_tokens, notes = option_window(self.options, self.px, self.now().date())
            self.centred_at = self.now().timestamp()
            for o in notes:
                if o not in self.stats["shape"] and len(self.stats["shape"]) < 20:
                    self.stats["shape"].append(o)
        tokens = [c["token"] for c in self.names.values()] + list(self.opt_tokens)
        sent = 0
        for i in range(0, len(tokens), BATCH):
            try:
                obj = self.api.quote(tokens[i:i + BATCH])
                self.stats["calls"] += 1
            except (Blocked, Refused):
                raise
            except Exception:                                         # noqa: BLE001 - a bad answer costs one cycle
                self.stats["errors"] += 1
                continue
            got, odd = parse_quote(obj)
            for o in odd:
                if o not in self.stats["shape"] and len(self.stats["shape"]) < 20:
                    self.stats["shape"].append(o)
            for tok, q in got.items():
                n = self.by_token.get(tok)
                if n:
                    self.px[self.names[n]["under"]] = q["ltp"]
                    q = {**q, "s": "cds", "e": self.names[n]["expiry"].isoformat()}      # the contract: a paper position records which month it holds
                elif tok in self.opt_tokens:
                    n = self.opt_tokens[tok]
                    q = {**q, "s": "copt"}                                    # a currency option: its own route (Angel One first)
                else:
                    continue
                self.stats["quotes"] += 1
                self.stats["books"] += "d" in q
                key = {k: v for k, v in q.items() if k != "t"}
                if self.last.get(n) == key:
                    continue                                          # nothing changed: no push, so a quiet market shows as an ageing price
                self.last[n] = key
                self.pusher.update(n, q)
                sent += 1
        self.stats["cycles"] += 1
        self.stats["pushed"] += sent
        return sent


def _at(hhmm: str, day: dt.date) -> dt.datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(h, m), IST)


def run(until: str, api_key: str, jwt: str, pusher, opener=None, now=lambda: dt.datetime.now(IST), sleep=time.sleep, interval: float = INTERVAL_S,
        nse: bool = False) -> dict:
    """Stream until `until` (HH:MM IST) or the currency close; with `nse`, the NSE/BSE universe too (angel_nse.py) in its own session.
    Returns the run's counts (no price, no token)."""
    start = now()
    stop = min(_at(until, start.date()), dt.datetime.combine(start.date(), SESSION[1], IST))
    master = load_master(opener)
    names = near_futures(parse_master(master), start.date())
    options = parse_options(master)
    rep = {"day": str(start.date()), "contracts": len(names), "stopped": "until"}
    if not names:
        rep["stopped"] = "no currency futures in Angel One's instrument master"
        return rep
    api = AngelData(api_key, jwt, opener=opener)
    feed = AngelFeed(api, names, pusher, now=now, options=options)
    nfeed = None
    if nse:
        from . import angel_nse as N
        uni = N.build(master, start.date())
        nfeed = N.NSEFeed(api, uni, pusher, now)
        rep.update(nse_quotes_listed=len(uni["quotes"]), nse_missing=len(uni["missing"]), nse_option_contracts=len(uni["options"]))
    blocks = 0
    if now().time() < SESSION[0]:
        wait = (dt.datetime.combine(start.date(), SESSION[0], IST) - now()).total_seconds()
        if wait > 0:
            sleep(wait)
    pusher.start()
    try:
        while now() < stop:
            t0 = time.monotonic()
            try:
                feed.cycle()
                if nfeed:
                    nfeed.cycle()
            except Blocked:
                # Angel One said slow down: halve the per-minute budget and wait a minute; only repeated refusals stop the day
                blocks += 1
                rep["blocks"] = blocks
                if blocks >= MAX_BLOCKS:
                    rep["stopped"] = f"blocked by Angel One (HTTP 429) {blocks} times: stopped for the day"
                    break
                api.limiter.pm = max(10, api.limiter.pm // 2)
                rep["per_minute"] = api.limiter.pm
                sleep(BACKOFF_S)
                continue
            except Refused:
                rep["stopped"] = "Angel One refused today's session"
                break
            sleep(max(0.0, interval - (time.monotonic() - t0)))
    finally:
        pusher.stop()
    rep.update(feed.stats, calls=feed.api.calls, push=pusher.stats())
    if nfeed:
        rep.update(nfeed.stats)
    return rep


class CountingPusher:
    """A pusher that sends nothing: it counts what a real one would have sent (the login check)."""

    def __init__(self):
        self.n, self.names = 0, set()

    def update(self, symbol: str, quote: dict | None) -> None:
        if quote:
            self.n += 1
            self.names.add(symbol)

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def stats(self) -> dict:
        return {"would_push": self.n, "instruments": len(self.names)}


def check(api_key: str, jwt: str, opener=None, today: dt.date | None = None) -> dict:
    """ONE round against Angel One with today's session, sending nothing anywhere: proves the login, the instrument master, the quotes and the option window before
    the first real session. The clock is held at midday. Returns counts only (no price, no token)."""
    day = today or dt.datetime.now(IST).date()
    master = load_master(opener)
    names = near_futures(parse_master(master), day)
    rep = {"day": str(day), "contracts": len(names)}
    if not names:
        rep["result"] = "no currency futures in Angel One's instrument master"
        return rep
    noon = dt.datetime.combine(day, dt.time(12, 0), IST)
    pusher = CountingPusher()
    feed = AngelFeed(AngelData(api_key, jwt, opener=opener), names, pusher, now=lambda: noon, options=parse_options(master))
    try:
        feed.cycle()
        rep["result"] = "ok" if pusher.n else "logged in, but no quote came back"
    except Refused:
        rep["result"] = "Angel One refused the session"
    except Blocked:
        rep["result"] = "blocked by Angel One (HTTP 429)"
    c = feed.api.calls
    rep.update(feed.stats, calls=c if isinstance(c, int) else len(c), **pusher.stats())
    return rep
