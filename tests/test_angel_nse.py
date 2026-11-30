"""Angel One for NSE and BSE (quantdesk/data/angel_nse.py): the public instrument master mapped to the desk's own names, so a price
from Angel One lands on the same row as Kite's; and the option window around the money."""
import datetime as dt

from quantdesk.data import angel_nse as N
from quantdesk.data.kite_universe import option_name

TODAY = dt.date(2026, 11, 30)


def row(exch, kind, name, token, symbol, expiry="", strike="-1"):
    return {"exch_seg": exch, "instrumenttype": kind, "name": name, "token": str(token), "symbol": symbol, "expiry": expiry, "strike": strike}


def master():
    rows = [row("NSE", "AMXIDX", "Nifty 50", 99926000, "Nifty 50"), row("NSE", "AMXIDX", "Nifty Bank", 99926009, "Nifty Bank"),
            row("BSE", "AMXIDX", "SENSEX", 99919000, "SENSEX"),
            row("NSE", "", "RELIANCE", 2885, "RELIANCE-EQ"), row("NSE", "", "TCS", 11536, "TCS-EQ")]
    for i, e in enumerate(("30DEC2026", "27JAN2027", "24FEB2027", "30MAR2027")):
        rows.append(row("NFO", "FUTIDX", "NIFTY", 50000 + i, f"NIFTY{e[:5]}{e[7:]}FUT", e))
    rows += [row("NFO", "FUTSTK", "RELIANCE", 60000, "RELIANCE30DEC26FUT", "30DEC2026"), row("NFO", "FUTSTK", "RELIANCE", 60001, "RELIANCE27JAN27FUT", "27JAN2027"),
             row("NFO", "FUTSTK", "INFY", 60002, "INFY30DEC26FUT", "30DEC2026"),              # an F&O stock with no cash row: reported missing
             row("NFO", "FUTIDX", "NIFTY", 49999, "NIFTY25NOV26FUT", "25NOV2026")]           # expired: ignored
    for e, d in (("01DEC2026", "01DEC26"), ("08DEC2026", "08DEC26"), ("30DEC2026", "30DEC26")):
        for k in range(25000, 26700, 50):
            for side in ("CE", "PE"):
                rows.append(row("NFO", "OPTIDX", "NIFTY", f"7{d[:2]}{k}{int(side == 'PE')}", f"NIFTY{d}{k}{side}", e, f"{k * 100}.000000"))
    for k in range(1300, 1700, 20):
        for side in ("CE", "PE"):
            rows.append(row("NFO", "OPTSTK", "RELIANCE", f"8{k}{int(side == 'PE')}", f"RELIANCE30DEC26{k}{side}", "30DEC2026", f"{k * 100}.000000"))
    rows.append(row("NFO", "OPTSTK", "RELIANCE", 81, "RELIANCE27JAN271500CE", "27JAN2027", "150000.0"))   # a later expiry: not a stock's window
    return rows


def test_the_master_maps_to_the_desks_own_names():
    u = N.build(master(), TODAY)
    q = u["quotes"]
    assert q["NIFTY"] == {"exch": "NSE", "token": "99926000", "s": "idx", "under": "NIFTY"} and q["SENSEX"]["exch"] == "BSE"
    assert q["RELIANCE"] == {"exch": "NSE", "token": "2885", "s": "eq", "under": "RELIANCE"}
    assert q["NIFTY-FUT"]["token"] == "50000" and q["NIFTY-FUT-2027-01-27"]["token"] == "50001" and q["NIFTY-FUT-2027-02-24"]["token"] == "50002"
    assert "NIFTY-FUT-2027-03-30" not in q                                       # three months for an index
    assert q["RELIANCE-FUT"]["e"] == "2026-12-30" and not any(k.startswith("RELIANCE-FUT-") for k in q)   # the near month only for a stock
    assert set(u["missing"]) >= {"FINNIFTY", "INFY"} and "TCS" not in q        # TCS has no future here, so it is not an F&O stock
    exps = sorted({o["expiry"] for o in u["options"] if o["under"] == "NIFTY"})
    assert exps == [dt.date(2026, 12, 1), dt.date(2026, 12, 8)]                 # an index: its nearest two expiries
    assert {o["expiry"] for o in u["options"] if o["under"] == "RELIANCE"} == {dt.date(2026, 12, 30)}


def test_the_strike_comes_from_the_trading_symbol_and_the_window_follows_the_price():
    assert N._strike("NIFTY01DEC2625800CE", "NIFTY", "2580000.000000") == 25800.0
    assert N._strike("odd", "NIFTY", "2580000") == 25800.0                       # not the symbol's shape: the scaled column
    u = N.build(master(), TODAY)
    w = N.window(u["options"], {"NIFTY": 25812.0, "RELIANCE": 1501.0})
    nifty = [v for v in w.values() if v["under"] == "NIFTY"]
    assert len(nifty) == 2 * 2 * (2 * N.INDEX_STEPS + 1)                         # two expiries, both sides, ten strikes a side of 25800
    assert option_name("NIFTY", dt.date(2026, 12, 1), 25800.0, "CE") in {v["name"] for v in nifty}
    rel = sorted({v["name"] for v in w.values() if v["under"] == "RELIANCE"})
    assert len(rel) == 2 * (2 * N.STOCK_STEPS + 1) and "RELIANCE30DEC261500CE" in rel
    assert not any(v["under"] == "NIFTY" for v in N.window(u["options"], {"RELIANCE": 1500.0}).values())   # no price, no window


def test_the_mapping_check_reports_counts_and_names_only():
    c = N.check(master(), TODAY)
    assert c["indices"]["NIFTY"] == "99926000" and c["missing_n"] >= 2 and c["by_segment"]["fut"] == 5          # NIFTY x3, RELIANCE, INFY (its future maps; its cash does not)
    assert ["NIFTY", "2026-12-01"] in [list(x) for x in c["index_chains"]]


# ---------------------------------------------------------------------------------------------------------------- the poller

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _q(tok, ltp):
    return {"symbolToken": tok, "ltp": ltp, "tradeVolume": 10, "opnInterest": 5, "percentChange": 0.1,
            "depth": {"buy": [{"price": ltp - 0.05, "quantity": 50, "orders": 1}], "sell": [{"price": ltp + 0.05, "quantity": 75, "orders": 1}]}}


class FakeAPI:
    def __init__(self, prices):
        self.prices, self.calls = prices, []

    def quote(self, tokens, exch="CDS"):
        self.calls.append((exch, list(tokens)))
        return {"status": True, "data": {"fetched": [_q(t, self.prices[(exch, t)]) for t in tokens if (exch, t) in self.prices]}}


class Pusher:
    def __init__(self):
        self.got = {}

    def update(self, n, q):
        self.got[n] = q


def _feed(at=dt.datetime(2026, 11, 30, 11, 0, tzinfo=IST)):
    u = N.build(master(), TODAY)
    prices = {(v["exch"], v["token"]): 100.0 for v in u["quotes"].values()}
    prices[("NSE", "99926000")] = 25812.0                                         # NIFTY
    prices[("NSE", "2885")] = 1501.0                                              # RELIANCE
    for o in u["options"]:
        prices[(o["exch"], o["token"])] = 12.5
    api, push = FakeAPI(prices), Pusher()
    clock = [at]
    return N.NSEFeed(api, u, push, lambda: clock[0]), api, push, clock


def test_a_cycle_pushes_spots_futures_stocks_and_the_option_windows_under_desk_names_one_exchange_a_call():
    f, api, push, _ = _feed()
    f.cycle()                                    # no price yet before this cycle: the window opens on the next
    f.cycle()
    assert push.got["NIFTY"]["s"] == "idx" and push.got["RELIANCE"]["s"] == "eq" and push.got["NIFTY-FUT"]["e"] == "2026-12-30"
    assert push.got["NIFTY01DEC2625800CE"]["s"] == "opt" and "d" in push.got["NIFTY01DEC2625800CE"]          # the book travels
    assert "RELIANCE30DEC261500PE" in push.got
    assert all(len(t) <= N.BATCH for _, t in api.calls)
    assert {ex for ex, _ in api.calls} <= {"NSE", "NFO", "BSE", "BFO"}
    spots = {("NSE", "99926000"), ("NSE", "99926009"), ("BSE", "99919000")}
    assert all((api.calls[0][0], t) in spots for t in api.calls[0][1])          # the index spots are asked for first


def test_unchanged_quotes_are_not_pushed_again_and_nothing_runs_outside_the_session():
    f, api, push, clock = _feed()
    f.cycle(); f.cycle()
    n = len(push.got)
    pushed = f.stats["nse_pushed"]
    f.cycle()
    assert f.stats["nse_pushed"] == pushed and len(push.got) == n                # the same prices: nothing new to send
    calls = len(api.calls)
    clock[0] = dt.datetime(2026, 11, 30, 15, 45, tzinfo=IST)
    f.cycle()
    clock[0] = dt.datetime(2026, 11, 29, 11, 0, tzinfo=IST)                     # a Sunday
    f.cycle()
    assert len(api.calls) == calls


def test_a_rate_refusal_slows_the_whole_feed_instead_of_ending_the_day(monkeypatch):
    from quantdesk.data import angel_feed as A
    names = {"USDINR-CDS": {"under": "USDINR", "expiry": dt.date(2026, 12, 29), "token": "1165", "symbol": "USDINR26DECFUT"}}
    monkeypatch.setattr(A, "load_master", lambda opener=None: master())
    monkeypatch.setattr(A, "near_futures", lambda c, d: names)

    class Lim:
        pm = 60

    class Api:
        limiter = Lim()

        def __init__(self):
            self.n, self.calls = 0, 0

        def quote(self, tokens, exch="CDS"):
            self.n += 1
            if self.n in (2, 3):
                raise A.Blocked()
            return {"status": True, "data": {"fetched": []}}

    api = Api()
    monkeypatch.setattr(A, "AngelData", lambda *a, **k: api)
    clock = [dt.datetime(2026, 11, 30, 14, 0, tzinfo=IST)]
    step = lambda s: clock.__setitem__(0, clock[0] + dt.timedelta(seconds=max(s, 5)))     # noqa: E731

    class P:
        def update(self, *a): pass
        def start(self): pass
        def stop(self): pass
        def stats(self): return {}
    rep = A.run("14:20", "k", "jwt", P(), now=lambda: clock[0], sleep=step, nse=True)
    assert rep["stopped"] == "until" and rep["blocks"] == 2 and rep["per_minute"] == 15         # two refusals: 60 -> 30 -> 15, and on to the end
    assert rep["nse_quotes_listed"] > 0
