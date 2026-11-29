"""The Fyers feed: MCX and currency prices, and their OPTION CHAINS, every five seconds, to the private live relay (docs/FEEDS.md).

The owner's split of 13 Nov 2026: Kite carries indices, stocks and options; **Fyers carries MCX** (and is currency's
second feed); Kotak stands behind everything. The relay's `feeds.routes` decides what is shown; this only pushes, under
the desk's own names (`CRUDEOIL-MCX`, `USDINR-CDS`, as the Kite recorder names them) and with the feed code `f`.

What it reads, all with GET and the day's token (deploy/fyers_autologin.py):
  * Fyers' public symbol master for MCX commodities and NSE currency derivatives, once at the start, to find the nearest
    unexpired future of every commodity and currency pair (Kite's rule: kite_universe._near_futures);
  * `/data/quotes` for all of them, 50 symbols a call (Fyers' limit), every cycle: last price, best bid and offer,
    volume, percent change;
  * `/data/depth` for the owner's watchlist names (config `desk.watchlist.commodities` and `.currencies`), a few a
    cycle in turn: five levels a side and the open interest, for the instrument page's ladder.

Fyers' limits: a per-second and a per-minute cap, and a user who breaks the per-minute cap more than three times in a
day is blocked for the rest of it. So every call goes through `Limiter` (well under the caps), and a 429 stops the feed
for the day at once instead of trying again.

DISPLAY ONLY, like the Kite live push: nothing is written to disk by this module (the CLI may wrap its pusher in a tape, quantdesk/data/tape.py, audit K-20,
which the workflow encrypts), nothing is read by the paper desk's decisions
except through the relay's quotes, and no order, position, holding, funds or profile endpoint is named in this file
(a test checks). The token is never printed, logged or put in an error.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

from .live_push import book_from_tick

DATA = "https://api-t1.fyers.in/data"
MASTERS = {      # (JSON, CSV) per segment: the JSON first, the CSV if the JSON cannot be read
    "mcx": ("https://public.fyers.in/sym_details/MCX_COM_sym_master.json", "https://public.fyers.in/sym_details/MCX_COM.csv"),
    "cds": ("https://public.fyers.in/sym_details/NSE_CD_sym_master.json", "https://public.fyers.in/sym_details/NSE_CD.csv"),
}
HOSTS = {"api-t1.fyers.in", "public.fyers.in"}
SUFFIX = {"mcx": "MCX", "cds": "CDS"}
EXCHANGE = {"mcx": "MCX", "cds": "NSE"}
QUOTE_BATCH = 50
INTERVAL_S = 5.0
DEPTH_PER_CYCLE = 2
CHAINS_PER_CYCLE = 3                  # option chains (one call each), in turn: each watchlist commodity and currency every few cycles
CHAIN_STRIKES = 8
TIMEOUT_S = 10.0
SESSIONS = {"mcx": (dt.time(8, 59), dt.time(23, 59)), "cds": (dt.time(8, 59), dt.time(17, 5))}    # MCX to 23:30 or 23:55 (US daylight saving), currency to 17:00
# Fyers' limits for the DATA APIs (quotes, depth, option chains), from 16 Oct 2026 (fyers.in/api-docs/v3/getting-started/plans-and-limits): Standard 5 a second, 50 a minute,
# 5,000 a day; Prime 10, 500 and 5,00,000. A user who breaks the minute cap more than three times in a day is blocked for the rest of it. Our own caps sit under each, and the
# day's calls are spread across the session (DayBudget), so the feed never runs out at lunchtime. config feeds.fyers_plan names the plan; an unknown one counts as Standard.
PLANS = {
    "standard": {"per_second": 3, "per_minute": 40, "per_day": 4500},
    "prime": {"per_second": 5, "per_minute": 250, "per_day": 450000},
}
DEFAULT_PLAN = "standard"
PER_SECOND, PER_MINUTE = PLANS[DEFAULT_PLAN]["per_second"], PLANS[DEFAULT_PLAN]["per_minute"]
EXTRAS_SHARE = 0.45                   # of the day's calls for the option chains and the books; the quotes, which every price on the board needs, take the rest
EXTRAS_PATTERN = ("c", "c", "c", "d")  # the spare calls in turn: three option chains for every book. The paper desk marks and exits MCX and currency options from the
#                                        chains (a mark older than 600 s is not used), so on Standard every watchlist chain must come round within that; a book is the app's
#                                        ladder and the futures' open interest, which moves slowly. Set from a simulated Standard day (tests/test_fyers_budget.py)
BUDGET_BURST = 8                      # the most calls a bucket can hold: a cycle's quote batches, or its books and chains


def plan_caps(plan: str | None) -> tuple[str, dict]:
    """The plan's caps by name; anything unknown is Standard (the tighter one)."""
    name = str(plan or "").strip().lower()
    return (name, PLANS[name]) if name in PLANS else (DEFAULT_PLAN, PLANS[DEFAULT_PLAN])


def _session_seconds_between(a: dt.datetime, b: dt.datetime) -> float:
    """Seconds of [a, b] that fall inside the day's trading window (the first open to the last close, IST)."""
    if b <= a:
        return 0.0
    lo, hi = min(o for o, _ in SESSIONS.values()), max(c for _, c in SESSIONS.values())
    total, day = 0.0, a.astimezone(IST).date()
    while dt.datetime.combine(day, dt.time(0), IST) < b:
        w0, w1 = dt.datetime.combine(day, lo, IST), dt.datetime.combine(day, hi, IST)
        total += max(0.0, (min(b, w1) - max(a, w0)).total_seconds())
        day += dt.timedelta(days=1)
    return total


def session_length_s() -> float:
    lo, hi = min(o for o, _ in SESSIONS.values()), max(c for _, c in SESSIONS.values())
    return (dt.datetime.combine(dt.date(2026, 1, 1), hi) - dt.datetime.combine(dt.date(2026, 1, 1), lo)).total_seconds()


class DayBudget:
    """A share of the day's calls, spread evenly across the trading window: a bucket that fills at share x per_day / (window seconds), only inside the window, and
    holds at most `burst`. Every run starts EMPTY: an earlier job of the same day is taken to have spent its whole share up to now, so however the day is split into
    jobs (the feed runs as three back-to-back jobs, and a job can be re-run), the day's calls stay under share x per_day."""

    def __init__(self, per_day: int, share: float, now, burst: int = BUDGET_BURST):
        self.rate = per_day * share / session_length_s()
        self.burst, self.now = float(burst), now
        self.tokens, self.at, self.spent = 0.0, now(), 0

    def _fill(self) -> None:
        t = self.now()
        self.tokens = min(self.burst, self.tokens + self.rate * _session_seconds_between(self.at, t))
        self.at = t

    def take(self, n: int = 1) -> bool:
        self._fill()
        if self.tokens + 1e-6 < n:                                                    # a clock's microsecond rounding is not a missing call
            return False
        self.tokens -= n
        self.spent += n
        return True

    def wait_s(self, n: int = 1) -> float:
        """Seconds of trading window until `n` calls are there (inf if `n` is more than the bucket holds)."""
        self._fill()
        if n > self.burst:
            return float("inf")
        return max(0.0, (n - self.tokens) / self.rate) if self.rate > 0 else float("inf")
AUTHORITY_ENDS = dt.date(2027, 12, 31)                                                           # docs/AUTONOMY.md: the owner's Fyers data exception ends on this date
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
TICKER = re.compile(r"^(MCX|NSE):([A-Z][A-Z0-9&]*?)(\d{2})([A-Z]{3})FUT$")                     # MCX:CRUDEOIL26DECFUT, NSE:USDINR26NOVFUT
CURRENCY = re.compile(r"^[A-Z]{6}$")                                                             # USDINR, EURUSD: not the interest-rate futures on the same segment


class Blocked(Exception):
    """Fyers answered 429: the user is blocked for the day. The feed stops."""


class Refused(Exception):
    """Fyers refused the token (401 or 403): today's login is not valid. The feed stops."""


class Limiter:
    """At most `per_second` calls in any second and `per_minute` in any minute."""

    def __init__(self, per_second: int = PER_SECOND, per_minute: int = PER_MINUTE, clock=time.monotonic, sleep=time.sleep):
        self.ps, self.pm, self.clock, self.sleep = per_second, per_minute, clock, sleep
        self.calls: deque[float] = deque()

    def wait(self) -> None:
        while True:
            now = self.clock()
            while self.calls and now - self.calls[0] >= 60:
                self.calls.popleft()
            last_s = sum(1 for t in self.calls if now - t < 1)
            if len(self.calls) < self.pm and last_s < self.ps:
                self.calls.append(now)
                return
            gap = (self.calls[0] + 60 - now) if len(self.calls) >= self.pm else 1 - (now - self.calls[-self.ps])
            self.sleep(max(0.05, gap))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None                                                  # the Authorization header must never travel to another host


def _rate_limited(obj) -> bool:
    """Fyers' rate-limit answer: code -429 (as a number or as text)."""
    return isinstance(obj, dict) and str(obj.get("code")).strip() in ("-429", "429")


class FyersData:
    """GET a Fyers data endpoint with the day's token: /data/quotes, /data/depth and /data/options-chain-v3 only (the Data Socket's one POST, /data/symbol-token,
    is in fyers_socket.py)."""

    PATHS = ("/quotes", "/depth", "/options-chain-v3", "/history")      # /history: MCX daily candles for MarketLens (fyers_history.py)

    def __init__(self, app_id: str, token: str, opener=None, limiter: Limiter | None = None, plan: str | None = None):
        if not app_id or not token:
            raise ValueError("no Fyers app id or token")
        self._auth = f"{app_id}:{token}"                              # Fyers' header: APP_ID:ACCESS_TOKEN (fyers_apiv3 FyersModel.header)
        self._open = opener or urllib.request.build_opener(_NoRedirect).open
        caps = plan_caps(plan)[1]
        self.limiter = limiter or Limiter(caps["per_second"], caps["per_minute"])
        self.calls = 0

    def get(self, path: str, params: dict) -> dict:
        if path not in self.PATHS:
            raise ValueError("not a market-data path")
        self.limiter.wait()
        self.calls += 1
        url = DATA + path + "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(url, headers={"Authorization": self._auth, "version": "3", "Accept": "application/json", "User-Agent": "quantdesk-fyers-data"})
        try:
            with self._open(req, timeout=TIMEOUT_S) as r:
                raw = r.read(4 << 20)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise Blocked() from None
            if e.code in (401, 403):
                raise Refused() from None
            try:                                                                    # Fyers can put its rate-limit code in an error's body: the same stop
                body = json.loads(e.read(1 << 16) or b"{}")
            except Exception:                                                       # noqa: BLE001 - an unreadable error body is just an error
                body = None
            if _rate_limited(body):
                raise Blocked() from None
            raise
        obj = json.loads(raw or b"{}")
        if _rate_limited(obj):                                                        # Fyers' rate-limit code, sent in the body too: the same stop as an HTTP 429
            raise Blocked()
        if isinstance(obj, dict) and obj.get("code") in (-15, -16, -17, -8):          # Fyers' "token invalid / expired / not authenticated" codes, sent with HTTP 200
            raise Refused()
        return obj if isinstance(obj, dict) else {}


# ---------------------------------------------------------------------------------------------------------------- the contracts

def _expiry(v) -> dt.date | None:
    """Fyers gives the expiry as epoch seconds (a number or a string of digits); the IST date of it."""
    try:
        s = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(s) or s < 1e9 or s > 1e10:
        return None
    return dt.datetime.fromtimestamp(s, IST).date()


def _contract(seg: str, ticker: str, under: str | None, expiry) -> dict | None:
    m = TICKER.match(str(ticker or "").strip())
    if not m or m.group(1) != EXCHANGE[seg]:
        return None
    u = str(under or "").strip().upper() or m.group(2)
    if seg == "cds" and not CURRENCY.match(u):
        return None
    e = _expiry(expiry)
    if e is None:
        return None
    return {"seg": seg, "under": u, "expiry": e, "ticker": m.group(0)}


def parse_master_json(seg: str, obj) -> list[dict]:
    """The JSON master: a dict keyed by ticker (or a list) of records with symTicker, underSym and expiryDate."""
    recs = obj.items() if isinstance(obj, dict) else ((None, r) for r in (obj if isinstance(obj, list) else []))
    out = []
    for key, r in recs:
        if not isinstance(r, dict):
            continue
        c = _contract(seg, r.get("symTicker") or key, r.get("underSym"), r.get("expiryDate"))
        if c:
            out.append(c)
    return out


def parse_master_csv(seg: str, text: str) -> list[dict]:
    """The CSV master has no header row: the ticker is the field shaped like EXCHANGE:NAMEyyMONFUT, the expiry the field of ten digits (epoch seconds)."""
    out = []
    for row in csv.reader(io.StringIO(text)):
        ticker = next((f.strip() for f in row if TICKER.match(f.strip())), None)
        expiry = next((f.strip() for f in row if re.fullmatch(r"\d{10}", f.strip())), None)
        if ticker and expiry:
            c = _contract(seg, ticker, None, expiry)
            if c:
                out.append(c)
    return out


def near_futures(contracts: list[dict], today: dt.date) -> dict[str, dict]:
    """{desk name: contract}: the nearest unexpired future of each commodity and currency pair, the same rule as Kite's."""
    best: dict[tuple, dict] = {}
    for c in contracts:
        if c["expiry"] < today:
            continue
        k = (c["seg"], c["under"])
        if k not in best or c["expiry"] < best[k]["expiry"]:
            best[k] = c
    return {f"{u}-{SUFFIX[s]}": c for (s, u), c in sorted(best.items())}


def fetch_text(url: str, opener=None) -> str:
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https" or u.hostname not in HOSTS:
        raise ValueError("not a Fyers host")
    with (opener or urllib.request.build_opener(_NoRedirect).open)(urllib.request.Request(url, headers={"User-Agent": "quantdesk-fyers-data"}), timeout=60) as r:
        return r.read(64 << 20).decode("utf-8", "replace")


def load_contracts(opener=None, segments=("mcx", "cds")) -> tuple[list[dict], list[str]]:
    out, notes = [], []
    for seg in segments:
        jurl, curl = MASTERS[seg]
        got: list[dict] = []
        try:
            got = parse_master_json(seg, json.loads(fetch_text(jurl, opener)))
        except Exception as e:                                       # noqa: BLE001 - the CSV is the second way
            notes.append(f"{seg}: JSON master unreadable ({type(e).__name__})")
        if not got:
            try:
                got = parse_master_csv(seg, fetch_text(curl, opener))
            except Exception as e:                                   # noqa: BLE001
                notes.append(f"{seg}: CSV master unreadable ({type(e).__name__})")
        if not got:
            notes.append(f"{seg}: no futures found in Fyers' symbol master")
        out += got
    return out, notes


# ---------------------------------------------------------------------------------------------------------------- the prices

def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _ist(tt) -> str | None:
    s = _num(tt)
    if s is None or s < 1e9 or s > 1e10:
        return None
    return dt.datetime.fromtimestamp(s, IST).strftime("%Y-%m-%d %H:%M:%S")


def parse_quotes(obj: dict) -> tuple[dict[str, dict], list[str]]:
    """{ticker: display quote} from a /data/quotes answer ({"d": [{"n": ticker, "s": "ok", "v": {...}}]}), and the key names of anything it could not read (never a value)."""
    out, odd = {}, []
    rows = obj.get("d")
    if not isinstance(rows, list):
        return {}, [f"quotes: no list under 'd' (keys {sorted(obj)[:12]})"]
    for r in rows:
        v = r.get("v") if isinstance(r, dict) else None
        n = (r.get("n") if isinstance(r, dict) else None) or (v.get("symbol") if isinstance(v, dict) else None)
        if not isinstance(v, dict) or not isinstance(n, str):
            odd.append(f"quotes: a row without 'n' and 'v' (keys {sorted(r)[:12] if isinstance(r, dict) else type(r).__name__})")
            continue
        if r.get("s") not in (None, "ok"):
            continue                                                 # a symbol Fyers does not know today: skipped, not a shape problem
        q = {"ltp": _num(v.get("lp")), "bid": _num(v.get("bid")), "ask": _num(v.get("ask")), "vol": _num(v.get("volume")), "chg": _num(v.get("chp"))}
        q = {k: x for k, x in q.items() if x is not None}
        if not q.get("ltp"):
            if "lp" not in v:
                odd.append(f"quotes: no 'lp' (keys {sorted(v)[:16]})")
            continue
        for k in ("bid", "ask"):
            if q.get(k, 1) <= 0:
                q.pop(k, None)
        if "bid" in q and "ask" in q and q["bid"] > q["ask"]:       # a crossed quote: its book is not shown
            q.pop("bid"), q.pop("ask")
        t = _ist(v.get("tt"))
        if t:
            q["t"] = t
        out[n] = q
    return out, odd


def parse_depth(obj: dict, ticker: str) -> tuple[dict, list[str]]:
    """The book and open interest of one /data/depth answer ({"d": {ticker: {"bids": [{price, volume, ord}], "ask": [...], "oi": ...}}}), in the shape the relay takes."""
    d = obj.get("d")
    rec = d.get(ticker) if isinstance(d, dict) else None
    if not isinstance(rec, dict) and isinstance(d, dict) and len(d) == 1:
        rec = next(iter(d.values()))
    if not isinstance(rec, dict):
        return {}, [f"depth: no record for the symbol (keys {sorted(d)[:6] if isinstance(d, dict) else sorted(obj)[:12]})"]

    def side(*names):
        for n in names:
            if isinstance(rec.get(n), list):
                return [{"price": lv.get("price"), "quantity": lv.get("volume", lv.get("qty", lv.get("quantity"))), "orders": lv.get("ord", lv.get("orders"))}
                        for lv in rec[n] if isinstance(lv, dict)]
        return None

    buy, sell = side("bids", "bid"), side("ask", "asks")
    odd = [] if buy is not None and sell is not None else [f"depth: no bid or ask list (keys {sorted(rec)[:20]})"]
    out = book_from_tick({"depth": {"buy": buy or [], "sell": sell or []}})
    oi = _num(rec.get("oi"))
    if oi is not None and oi >= 0:
        out["oi"] = oi
    return out, odd


_MON = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")


def option_name(u: str, expiry: dt.date, strike: float, side: str) -> str:
    """The desk's one name for an option (kite_universe.option_name): CRUDEOIL17NOV265800CE, USDINR20NOV2684.25PE."""
    k = round(float(strike), 4)
    k = int(k) if k.is_integer() else k
    return f"{u}{expiry.day:02d}{_MON[expiry.month - 1]}{expiry.year % 100:02d}{k}{side}"


def _chain_expiry(data: dict) -> dt.date | None:
    """The chain's own expiry: the first of `expiryData` (the nearest, which is what a call without a timestamp returns)."""
    for e in (data.get("expiryData") or [])[:1]:
        if isinstance(e, dict):
            d = _expiry(e.get("expiry"))
            if d:
                return d
            try:
                return dt.datetime.strptime(str(e.get("date", "")), "%d-%m-%Y").date()
            except ValueError:
                return None
    return None


def parse_chain(obj: dict, u: str, label: str = "mopt") -> tuple[dict[str, dict], list[str]]:
    """{desk option name: quote} from an /options-chain-v3 answer ({"data": {"expiryData": [...], "optionsChain": [{strike_price, option_type, ltp, bid, ask, oi, volume, ltpchp}]}})."""
    data = obj.get("data") if isinstance(obj.get("data"), dict) else None
    rows = (data or {}).get("optionsChain") or (data or {}).get("options_chain")
    if not isinstance(rows, list):
        return {}, [f"chain: no data.optionsChain list (keys {sorted(obj)[:10]}{', data keys ' + str(sorted(data)[:12]) if data else ''})"]
    exp = _chain_expiry(data)
    if exp is None:
        return {}, [f"chain: no expiry in data.expiryData (keys {sorted(data)[:12]})"]
    out, odd = {}, []
    for r in rows:
        if not isinstance(r, dict):
            continue
        side = str(r.get("option_type") or "").upper()
        if side not in ("CE", "PE"):
            continue                                                 # the underlying's own row
        k, lp = _num(r.get("strike_price")), _num(r.get("ltp"))
        if k is None or k <= 0 or lp is None:
            if "strike_price" not in r:
                odd.append(f"chain: an option row without strike_price (keys {sorted(r)[:16]})")
            continue
        q = {"ltp": lp, "bid": _num(r.get("bid")), "ask": _num(r.get("ask")), "oi": _num(r.get("oi")), "vol": _num(r.get("volume")), "chg": _num(r.get("ltpchp")), "s": label}
        q = {kk: v for kk, v in q.items() if v is not None}
        if q.get("bid", 1) <= 0 or q.get("ask", 1) <= 0 or ("bid" in q and "ask" in q and q["bid"] > q["ask"]):
            q.pop("bid", None), q.pop("ask", None)
        if q["ltp"] > 0 or "bid" in q:
            out[option_name(u, exp, k, side)] = q
    return out, odd


# ---------------------------------------------------------------------------------------------------------------- the loop

class FyersFeed:
    def __init__(self, api: FyersData, names: dict[str, dict], depth_names: list[str], pusher, depth_per_cycle: int = DEPTH_PER_CYCLE, now=lambda: dt.datetime.now(IST),
                 quotes_budget: DayBudget | None = None, extras_budget: DayBudget | None = None, socket=None):
        self.api, self.names, self.pusher, self.now = api, names, pusher, now
        self.qb, self.xb = quotes_budget, extras_budget                    # None: no day budget (the one-round login check)
        self.socket = socket                                               # fyers_socket.FyersSocket: the futures' quotes, streamed; None: quotes by REST
        self.by_ticker = {c["ticker"]: n for n, c in names.items()}
        self.depth_names = [n for n in depth_names if n in names]
        self.per = max(0, int(depth_per_cycle))
        self.turn = 0
        self.chain_names = [n for n in self.depth_names]                    # the watchlist's commodities and currencies: their option chains, in turn
        self.chain_turn = 0
        self.chains_per = CHAINS_PER_CYCLE
        self.extra_i = 0                                                   # where the spare calls are in EXTRAS_PATTERN
        self.last_opt: dict[str, dict] = {}
        self.oi: dict[str, float] = {}
        self.last: dict[str, dict] = {}
        self.last_book: dict[str, dict] = {}
        self.stats = {"cycles": 0, "quote_calls": 0, "depth_calls": 0, "quotes": 0, "pushed": 0, "books": 0, "errors": 0, "shape": [], "budget_skips": 0,
                      "socket_rounds": 0}

    def _open(self, name: str) -> bool:
        a, b = SESSIONS[self.names[name]["seg"]]
        return a <= self.now().time() <= b

    def _note(self, odd: list[str]) -> None:
        for o in odd:
            if o not in self.stats["shape"] and len(self.stats["shape"]) < 20:
                self.stats["shape"].append(o)

    def _rest_names(self) -> list[str]:
        """The open contracts whose quotes come by REST this round: all of them, or, while the socket streams, those it does not carry."""
        live = [n for n in self.names if self._open(n)]
        if not self.streaming():
            return live
        on_socket = self.socket.seen()                                # a contract stays on REST until the socket has carried it at least once
        return [n for n in live if self.names[n]["ticker"] not in on_socket]

    def quote_calls_needed(self) -> int:
        """The quote batches one round needs now (50 contracts a call)."""
        return math.ceil(len(self._rest_names()) / QUOTE_BATCH)

    def streaming(self) -> bool:
        """The socket is delivering the futures' quotes (data in the last minute)."""
        return self.socket is not None and self.socket.delivering()

    def _spend(self, budget: DayBudget | None) -> bool:
        if budget is None or budget.take(1):
            return True
        if budget is self.xb and self.qb is not None and self.streaming() and self.qb.take(1):
            return True                                               # the quotes stream: their share of the day goes to the chains and books
        self.stats["budget_skips"] += 1
        if budget is self.qb:
            self.stats["quote_skips"] = self.stats.get("quote_skips", 0) + 1     # a quote batch the pace did not wait for: should stay at 0
        return False

    def cycle(self) -> int:
        """One round: quotes for every open contract, then, from what the day's budget leaves, the next option chains and books of the watchlist names; returns
        how many changed quotes went to the pusher."""
        live = [n for n in self.names if self._open(n)]
        quotes: dict[str, dict] = {}
        if self.streaming():                                          # the socket has the quotes: no REST call for the contracts it carries this round
            self.stats["socket_rounds"] += 1
            open_now = set(live)
            for t, q in self.socket.latest().items():
                n = self.by_ticker.get(t)
                if n in open_now:
                    quotes[n] = q
        tickers = [self.names[n]["ticker"] for n in self._rest_names()]
        for i in range(0, len(tickers), QUOTE_BATCH):
            if not self._spend(self.qb):
                break                                                 # the day's quote budget is used up for now: the rest wait for the next round
            try:
                obj = self.api.get("/quotes", {"symbols": ",".join(tickers[i:i + QUOTE_BATCH])})
                self.stats["quote_calls"] += 1
            except (Blocked, Refused):
                raise
            except Exception:                                         # noqa: BLE001 - a bad answer costs one cycle, not the feed
                self.stats["errors"] += 1
                continue
            got, odd = parse_quotes(obj)
            self._note(odd)
            for t, q in got.items():
                if t in self.by_ticker:
                    quotes[self.by_ticker[t]] = q
        want_c = [n for n in self.chain_names if n in live]
        want = [n for n in self.depth_names if n in live]
        plan_c = [want_c[(self.chain_turn + i) % len(want_c)] for i in range(min(self.chains_per, len(want_c)))] if want_c else []
        plan_d = [want[(self.turn + i) % len(want)] for i in range(min(self.per, len(want)))] if want else []
        order, left = [], {"c": [("c", n) for n in plan_c], "d": [("d", n) for n in plan_d]}
        k = self.extra_i
        while left["c"] or left["d"]:                                 # chains and books by EXTRAS_PATTERN's turns, so a short budget shares itself between them
            want_kind = EXTRAS_PATTERN[k % len(EXTRAS_PATTERN)]
            kind = want_kind if left[want_kind] else ("d" if want_kind == "c" else "c")
            order.append(left[kind].pop(0))
            k += 1
        opts: dict[str, dict] = {}
        fresh: dict[str, dict] = {}                                   # books fetched in THIS cycle: only these are sent, so a ladder is never older than its timestamp says
        for kind, n in order:
            if not self._spend(self.xb):
                break                                                 # the day's budget for chains and books is used up for now
            self.extra_i += 1                                         # the next spare call is the pattern's next turn
            if kind == "c":
                self.chain_turn += 1
                try:
                    obj = self.api.get("/options-chain-v3", {"symbol": self.names[n]["ticker"], "strikecount": CHAIN_STRIKES})
                    self.stats["chain_calls"] = self.stats.get("chain_calls", 0) + 1
                except (Blocked, Refused):
                    raise
                except Exception:                                     # noqa: BLE001
                    self.stats["errors"] += 1
                    continue
                got, odd = parse_chain(obj, self.names[n]["under"] if "under" in self.names[n] else n.rsplit("-", 1)[0], "mopt" if self.names[n]["seg"] == "mcx" else "copt")
                self._note(odd)
                opts.update(got)
                continue
            self.turn += 1
            try:
                obj = self.api.get("/depth", {"symbol": self.names[n]["ticker"], "ohlcv_flag": 1})
                self.stats["depth_calls"] += 1
            except (Blocked, Refused):
                raise
            except Exception:                                         # noqa: BLE001
                self.stats["errors"] += 1
                continue
            book, odd = parse_depth(obj, self.names[n]["ticker"])
            self._note(odd)
            if book:
                fresh[n] = book
                self.stats["books"] += 1
                if "oi" in book:
                    self.oi[n] = book["oi"]
        for name, q in opts.items():                                  # an option is pushed when it moved, like everything else
            key = {k: v for k, v in q.items() if k != "t"}
            if self.last_opt.get(name) != key:
                self.last_opt[name] = key
                self.pusher.update(name, q)
                self.stats["options_pushed"] = self.stats.get("options_pushed", 0) + 1
        sent = 0
        for n, q in quotes.items():
            full = {**q, "s": self.names[n]["seg"], "e": self.names[n]["expiry"].isoformat()}      # the contract: a paper position records which month it holds
            if "oi" in q:
                self.oi[n] = q["oi"]                                  # the socket streams the open interest with the price
            elif n in self.oi:
                full["oi"] = self.oi[n]                               # open interest moves slowly: the last one read stands between depth turns
            key = {k: v for k, v in full.items() if k != "t"}
            book = fresh.get(n)
            new_book = book is not None and book.get("d") != self.last_book.get(n)
            if self.last.get(n) == key and not new_book:
                continue                                              # nothing changed: no push, so a quiet market shows as an ageing price, not a fresh one
            self.last[n] = key
            if book is not None:                                      # the ladder and the bid/offer from the same book, read moments after the quote
                full.update({k: v for k, v in book.items() if k in ("d", "bid", "ask", "bid_qty", "ask_qty")})
                self.last_book[n] = book.get("d")
            self.pusher.update(n, full)
            sent += 1
        self.stats["cycles"] += 1
        self.stats["quotes"] += len(quotes)
        self.stats["pushed"] += sent
        return sent


def depth_watch(watchlist: dict) -> list[str]:
    """The desk names of the owner's watchlist commodities and currencies (config desk.watchlist)."""
    out = []
    for key, suffix in (("commodities", "MCX"), ("currencies", "CDS")):
        for x in (watchlist or {}).get(key) or []:
            n = str(x).strip().upper()
            if n:
                out.append(f"{n}-{suffix}")
    return out


def _at(hhmm: str, day: dt.date) -> dt.datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return dt.datetime.combine(day, dt.time(h, m), IST)


def run(until: str, app_id: str, token: str, pusher, watchlist: dict | None = None, opener=None, now=lambda: dt.datetime.now(IST),
        sleep=time.sleep, interval: float = INTERVAL_S, plan: str | None = None, use_socket: bool = False, socket_factory=None) -> dict:
    """Stream until `until` (HH:MM IST), within the plan's caps and its day budget. Returns the run's counts (no price, no token)."""
    start = now()
    stop = _at(until, start.date())
    contracts, notes = load_contracts(opener)
    names = near_futures(contracts, start.date())
    plan_name, caps = plan_caps(plan)
    if plan and plan_name != str(plan).strip().lower():
        notes = [*notes, f"unknown Fyers plan {str(plan)[:20]!r}: Standard's caps are used"]
    rep = {"day": str(start.date()), "contracts": len(names), "notes": notes, "stopped": "until", "plan": plan_name, "per_day": caps["per_day"]}
    if not names:
        rep["stopped"] = "no contracts"
        return rep
    qb, xb = DayBudget(caps["per_day"], 1 - EXTRAS_SHARE, now), DayBudget(caps["per_day"], EXTRAS_SHARE, now)
    batches = math.ceil(len(names) / QUOTE_BATCH)
    if batches > 1 and plan_name == "standard":
        slow = (f"{len(names)} contracts need {batches} quote calls a round: on Standard a round then comes every "
                f"{batches / qb.rate:.0f} s, over the paper desk's 30 s quote age for a fill")
        rep["notes"] = [*rep["notes"], slow]
    api = FyersData(app_id, token, opener=opener, plan=plan_name)
    sock = None
    feed = FyersFeed(api, names, depth_watch(watchlist or {}), pusher, now=now, quotes_budget=qb, extras_budget=xb)
    first = min(a for a, _ in SESSIONS.values())
    if now().time() < first:                                          # before the open: sleep to it instead of polling a closed market
        wait = (dt.datetime.combine(start.date(), first, IST) - now()).total_seconds()
        if wait > 0:
            sleep(wait)
    pusher.start()
    try:
        if use_socket:                                                # after the wait for the open, so an early job holds no idle socket
            try:
                sock = feed.socket = _start_socket(app_id, token, names, plan_name, api, rep, opener, socket_factory)
            except Blocked:
                rep["stopped"] = "blocked by Fyers (rate limit, 429): stopped for the day"
                stop = now()                                          # no round at all: the day is over for this feed
        first_wait = qb.wait_s(min(max(1, feed.quote_calls_needed()), BUDGET_BURST)) + 0.05     # a job starts with an empty budget: its first round waits for its calls
        sleep(max(0.0, min(first_wait, (stop - now()).total_seconds())))
        while now() < stop:
            t0 = time.monotonic()
            try:
                feed.cycle()
            except Blocked:
                rep["stopped"] = "blocked by Fyers (rate limit, 429): stopped for the day"
                break
            except Refused:
                rep["stopped"] = "Fyers refused today's token"
                break
            if all(now().time() > b for _, b in SESSIONS.values()):
                rep["stopped"] = "every session closed"
                break
            need = min(feed.quote_calls_needed(), BUDGET_BURST)
            pace = qb.wait_s(need) + 0.05 if need else 0.0           # the day's budget sets the pace (a hair over, so the round finds its calls there): at most one
#                                                                           round an `interval`, and no faster than the budget allows
            left = (stop - now()).total_seconds()
            sleep(max(0.0, min(max(interval - (time.monotonic() - t0), pace), max(left, 0.0))))
    finally:
        pusher.stop()
        if sock is not None:
            sock.stop()
            rep["socket"] = {k: v for k, v in sock.stats.items()}
    rep.update({k: v for k, v in feed.stats.items()}, calls=feed.api.calls, push=pusher.stats(), budget_spent={"quotes": qb.spent, "extras": xb.spent})
    return rep


def _start_socket(app_id: str, token: str, names: dict, plan: str, api, rep: dict, opener=None, factory=None):
    """The Data Socket for the near futures, within the plan's symbol cap; None (and a note) when it cannot start: the REST feed then carries the quotes."""
    from . import fyers_socket as FS
    tickers = sorted(c["ticker"] for c in names.values())[:FS.SYMBOL_CAP.get(plan, FS.SYMBOL_CAP["standard"])]
    try:
        if isinstance(getattr(api, "calls", None), int):
            api.calls += 1                                            # one data-API call, counted with the rest
        topics, unknown = FS.symbol_topics(app_id, token, tickers, opener=opener, limiter=getattr(api, "limiter", None))
        sock = (factory or FS.FyersSocket)(app_id, token, topics)
        sock.start()
    except FS.RateLimited:
        raise Blocked() from None                                     # Fyers' rate limit on this call too: the same stop as on any data call
    except FS.SocketRefused as e:
        rep["notes"] = [*rep["notes"], f"Data Socket not used: {e}"]
        return None
    except Exception as e:                                            # noqa: BLE001 - whatever went wrong here, the REST feed carries on as before
        rep["notes"] = [*rep["notes"], f"Data Socket not used: it could not start ({type(e).__name__})"]
        return None
    rep["socket_symbols"] = len(topics)
    if unknown:
        rep["notes"] = [*rep["notes"], f"{len(unknown)} futures unknown to the Data Socket: their quotes stay on REST"]
    return sock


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


def check(app_id: str, token: str, watchlist: dict | None = None, opener=None, today: dt.date | None = None, use_socket: bool = False, socket_factory=None,
          socket_wait_s: float = 20.0, sleep=time.sleep) -> dict:
    """ONE round against Fyers with today's token, sending nothing anywhere: proves the login, the instrument list, the quotes, a book and the option chains before
    the first real session (owner, 14 Nov 2026: "Confirm the broker integration status"). The clock is held at midday so every contract counts as open: on a weekend
    Fyers answers with the last prices. Returns counts only (no price, no token)."""
    day = today or dt.datetime.now(IST).date()
    contracts, notes = load_contracts(opener)
    names = near_futures(contracts, day)
    rep = {"day": str(day), "contracts": len(names), "notes": notes}
    if not names:
        rep["result"] = "no MCX or currency futures in Fyers' instrument list"
        return rep
    noon = dt.datetime.combine(day, dt.time(12, 0), IST)
    pusher = CountingPusher()
    feed = FyersFeed(FyersData(app_id, token, opener=opener), names, depth_watch(watchlist or {}), pusher, now=lambda: noon)
    try:
        feed.cycle()
        rep["result"] = "ok" if pusher.n else "logged in, but no quote came back"
    except Refused:
        rep["result"] = "Fyers refused the token"
    except Blocked:
        rep["result"] = "blocked by Fyers (HTTP 429)"
    if use_socket and rep.get("result") == "ok":                       # the Data Socket too: log in, subscribe, and wait for the first quotes
        sub: dict = {"notes": []}
        try:
            sock = _start_socket(app_id, token, names, DEFAULT_PLAN, feed.api, sub, opener, socket_factory)
        except Blocked:
            sock, sub["notes"] = None, ["blocked by Fyers (HTTP 429)"]
        if sock is None:
            rep["socket"] = {"result": "not started", "notes": sub["notes"]}
        else:
            waited, got = 0.0, {}
            while waited < socket_wait_s and not got and not sock.stats.get("stopped"):
                sleep(1.0)
                waited += 1.0
                got = sock.latest()
            sock.stop()
            rep["socket"] = {"result": "ok" if got else (sock.stats.get("stopped") or "no quote came in time"), "symbols": sub.get("socket_symbols", 0),
                             "quotes": len(got), **{k: sock.stats.get(k) for k in ("connects", "frames", "unread", "message_codes")}}
    c = feed.api.calls
    rep.update(feed.stats, calls=c if isinstance(c, int) else len(c), **pusher.stats())
    return rep
