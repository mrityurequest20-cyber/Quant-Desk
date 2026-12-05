"""Why it moved (marketlens/news/why.py): the move's split, the reason, the headline picker, and the search's failure."""
import numpy as np
import pandas as pd

from marketlens.news import why as WY


def _panel(rets, beta=None, start="2026-06-01"):
    idx = pd.bdate_range(start, periods=len(rets) + 1)
    close = 100 * np.cumprod(np.r_[1.0, 1 + np.asarray(rets)])
    p = pd.DataFrame({"close": close}, index=idx)
    if beta is not None:
        p["beta_n"] = beta
    return p


def _story(title, ts, pub="Moneycontrol"):
    return {"id": title[:8], "ts": pd.Timestamp(ts, tz="Asia/Kolkata").tz_convert("UTC"), "title": title, "publisher": pub, "link": "https://x/" + title[:5]}


def test_split_market_and_own():
    rng = np.random.default_rng(1)
    n = rng.normal(0, 0.008, 120)
    n[-1] = -0.02
    s = 1.2 * n + rng.normal(0, 0.004, 120)
    s[-1] = 1.2 * -0.02 - 0.001
    nifty, stock = _panel(n), _panel(s, beta=1.2)
    m = WY.split_move(stock, nifty["close"], is_index=False)
    assert abs(m["market"] - (-0.024)) < 0.002 and abs(m["own"]) < 0.004
    assert WY.reason(m) == "market"
    s2 = s.copy()
    s2[-1] = 0.05                                               # up 5% on a day NIFTY fell 2%: its own story
    m2 = WY.split_move(_panel(s2, beta=1.2), nifty["close"], is_index=False)
    assert WY.reason(m2) == "own" and m2["z"] > 3


def test_index_is_its_own_move():
    m = WY.split_move(_panel([0.001] * 80 + [-0.015]), None, is_index=True)
    assert m["market"] is None and abs(m["own"] + 0.015) < 1e-9


def test_pick_top_and_big_own_moves():
    moves = {"A": {"chg": 0.03, "z": 1.0}, "B": {"chg": -0.02, "z": 0.5}, "C": {"chg": 0.004, "z": 2.4}, "D": {"chg": 0.001, "z": 0.1}, "E": None}
    assert WY.pick(moves, top=2) == ["A", "B", "C"]


def test_choose_names_window_noise_and_same_story():
    since, until = WY.window("2026-12-03", [pd.Timestamp("2026-12-02")])
    df = pd.DataFrame([
        _story("ITC takes a breather, stock falls below Rs 300 mark after seven days", "2026-12-03 16:02"),
        _story("ITC stock falls below Rs 300 after seven days of gains", "2026-12-03 16:30", "ET"),         # the same story again
        _story("GSTAT sets aside interest on erroneous GST refund without proven ITC utilisation", "2026-12-03 19:56"),
        _story("ITC Grand Central hosts festive Christmas tree lighting", "2026-12-03 21:08"),
        _story("ITC shares rally 4% after Q2 results beat", "2026-12-01 11:00"),                           # before the window
        _story("Reliance shares jump on Jio listing plan", "2026-12-03 12:00"),                             # not about ITC
        _story("Divi's Labs, Hitachi and 6 other large-cap stocks that delivered 95% in 2026", "2026-12-03 10:00"),
    ])
    got = WY.choose(df, "ITC", '"ITC"', since, until, is_index=False)
    assert len(got) == 1 and "falls below Rs 300" in got[0]["t"]        # one story, told twice, kept once
    assert got[0]["ts"].startswith("2026-12-03 16:") and got[0]["link"].startswith("https://")


def test_score_prefers_the_move_described():
    assert WY.score("BSE shares rally as SEBI clears MSCI India derivatives", "BSE") > WY.score("BSE to hold investor meet", "BSE")
    assert WY.score("Buy, Sell Or Hold: Trent, M&M, Divi's Labs and DLF", "DIVISLAB") <= 0
    assert WY.score("BHEL Share Price Today - Bharat Heavy Electricals on NSE/BSE", "BHEL") <= 0


def test_window_from_previous_close():
    since, until = WY.window("2026-12-01", [pd.Timestamp("2026-11-27"), pd.Timestamp("2026-11-28")])
    assert since == pd.Timestamp("2026-11-28 15:30", tz="Asia/Kolkata") and until == pd.Timestamp("2026-12-01 23:59", tz="Asia/Kolkata")


def test_explain_search_failure_and_lines():
    rng = np.random.default_rng(2)
    n = rng.normal(0, 0.008, 100)
    panels = {"NIFTY": _panel(n), "PAYTM": _panel(np.r_[rng.normal(0, 0.02, 99), 0.09], beta=1.0)}
    kinds = {"NIFTY": "index", "PAYTM": "stock"}

    def fetch(sym, q, a, b):
        if sym == "NIFTY":
            raise ConnectionError("blocked")
        d = panels["PAYTM"].index[-1].date()
        return pd.DataFrame([_story("Paytm shares surge 9% after RBI nod for payment aggregator licence", f"{d} 11:00")])
    res = WY.explain(panels, kinds, {"PAYTM": '"Paytm"', "NIFTY": '"Nifty"'}, fetch, say=lambda *_: None)
    by = {r["symbol"]: r for r in res["rows"]}
    assert by["PAYTM"]["searched"] and by["PAYTM"]["items"][0]["t"].startswith("Paytm shares surge")
    assert by["NIFTY"]["searched"] is False and WY.line(by["NIFTY"]) == "the news search did not answer tonight"
    assert "no story" in WY.line({"why": "own", "searched": True})
    assert WY.line({"why": "market", "market": -0.024, "chg": -0.025, "beta": 1.2}).startswith("moved with the market")
