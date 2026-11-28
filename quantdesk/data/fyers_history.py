"""MCX price history from Fyers, for MarketLens's Commodities page: daily candles of each commodity's continuous
future, sent to the PRIVATE live relay (deploy/cloudflare/mcxhist.js) and shown only on the owner's devices with the
live read key. Licensed data: it never goes to the public site, a release or the repository (docs/AUTONOMY.md, the
owner's Fyers authority).

Fyers' /data/history with cont_flag=1 joins the expiring contracts into one series. A day call covers at most a year,
so each run asks, per commodity: this year and last year (the newest data, refreshed), plus ONE older year the relay
does not hold yet, back to FROM_YEAR. A full history fills in over a few runs and a run costs at most three calls a
commodity, through the feed's own rate limiter. Read-only GETs; the token is never printed.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import urllib.request

from . import fyers_feed as F

COMMODITIES = ("CRUDEOIL", "NATURALGAS", "GOLD", "SILVER", "COPPER")      # the minis follow the same prices
FROM_YEAR = 2019
MAX_ROWS = 400                                                             # a year of MCX sessions, with room


def parse_candles(obj: dict) -> list[list]:
    """Fyers' history answer -> [[YYYY-MM-DD, open, high, low, close, volume, oi|None], ...] by IST day."""
    if not isinstance(obj, dict) or obj.get("s") != "ok":
        return []
    out = []
    for c in obj.get("candles") or []:
        if not isinstance(c, (list, tuple)) or len(c) < 6:
            continue
        try:
            day = (dt.datetime.fromtimestamp(int(c[0]), dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)).date().isoformat()
            o, h, l, cl, v = (float(x) for x in c[1:6])
        except (TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(x) for x in (o, h, l, cl, v)) or min(o, h, l, cl) <= 0 or h < l:
            continue
        oi = float(c[6]) if len(c) > 6 and isinstance(c[6], (int, float)) and math.isfinite(c[6]) else None
        out.append([day, o, h, l, cl, v, oi])
    return out


def year_range(year: int, today: dt.date) -> tuple[str, str]:
    a = dt.date(year, 1, 1)
    b = min(dt.date(year, 12, 31), today)
    return a.isoformat(), b.isoformat()


def plan_years(held: set[int], today: dt.date, from_year: int = FROM_YEAR) -> list[int]:
    """This year and last year always; then the newest older year not yet held."""
    want = [today.year, today.year - 1]
    older = [y for y in range(today.year - 2, from_year - 1, -1) if y not in held]
    return want + older[:1]


def fetch_year(fd: "F.FyersData", symbol: str, year: int, today: dt.date) -> list[list]:
    a, b = year_range(year, today)
    return parse_candles(fd.get("/history", {"symbol": symbol, "resolution": "D", "date_format": "1", "range_from": a,
                                             "range_to": b, "cont_flag": "1", "oi_flag": "1"}))


def push(url: str, ingest: str, name: str, rows: list[list], opener=None) -> dict:
    """POST one commodity's rows to the relay; its answer says which years it now holds."""
    body = json.dumps({"name": name, "rows": rows[:MAX_ROWS]}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/live/mcxhist/ingest", data=body, method="POST",
                                 headers={"Authorization": "Bearer " + ingest, "Content-Type": "application/json", "User-Agent": "quantdesk-mcx-history"})
    with (opener or urllib.request.urlopen)(req, timeout=20) as r:
        return json.loads(r.read(1 << 16) or b"{}")


def run(fd: "F.FyersData", symbols: dict[str, str], url: str, ingest: str, today: dt.date, opener=None, say=print) -> dict:
    """symbols: {commodity: Fyers symbol of its near future}. Returns counts (no price, no token)."""
    report = {"commodities": 0, "calls": 0, "rows": 0, "errors": 0}
    for name in COMMODITIES:
        sym = symbols.get(name)
        if not sym:
            say(f"  {name}: no near future in Fyers' master")
            continue
        held: set[int] = set()
        try:                                                      # an empty push tells us what the relay holds already
            held = set(push(url, ingest, name, [], opener).get("years") or [])
        except Exception as e:                                    # noqa: BLE001 - the relay down: try the rest anyway
            say(f"  {name}: the relay did not answer ({type(e).__name__})")
        sent = 0
        for y in plan_years(held, today):
            try:
                rows = fetch_year(fd, sym, y, today)
                report["calls"] += 1
                if rows:
                    push(url, ingest, name, rows, opener)
                    sent += len(rows)
            except F.Blocked:
                say("  Fyers' rate limit: stopping the history for today")
                report["errors"] += 1
                return report
            except Exception as e:                                # noqa: BLE001 - one year failing skips only itself
                report["errors"] += 1
                say(f"  {name} {y}: {type(e).__name__}")
        report["commodities"] += 1
        report["rows"] += sent
        say(f"  {name}: {sent} daily rows sent")
    return report
