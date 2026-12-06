"""Results-day scorecard (engine/eventmoves.py): the timing of each announcement, the priced move, the straddle
seller's result, the one-contract IV change and the summary's tests."""
import math

import numpy as np
import pandas as pd

from marketlens import universe as U
from marketlens.engine import eventmoves as EM

DAYS = pd.bdate_range("2026-10-01", "2026-10-31")


def test_timing_puts_each_announcement_on_the_right_side_of_the_close():
    # Fri 16 Oct 2026 after the close -> Fri close to Mon close; Tue 20 Oct in market hours -> Mon close to Tue close
    assert EM.sessions("2026-10-16 16:30", DAYS)[:2] == (pd.Timestamp("2026-10-16"), pd.Timestamp("2026-10-19"))
    assert EM.sessions("2026-10-16 16:30", DAYS)[2] == "after the close"
    assert EM.sessions("2026-10-20 13:05", DAYS)[:2] == (pd.Timestamp("2026-10-19"), pd.Timestamp("2026-10-20"))
    assert EM.sessions("2026-10-20 08:40", DAYS)[:2] == (pd.Timestamp("2026-10-19"), pd.Timestamp("2026-10-20"))
    # a Saturday board meeting: the last close before (Fri) to the next session (Mon)
    assert EM.sessions("2026-10-17 14:00", DAYS) == (pd.Timestamp("2026-10-16"), pd.Timestamp("2026-10-19"), "on a closed day")
    assert EM.sessions("2026-10-30 17:00", DAYS) is None          # no session after it in the history yet
    assert EM.sessions("2026-10-01 11:00", DAYS) is None          # no close before it


def test_filings_give_one_announcement_a_quarter_from_its_first_results_filing():
    f = pd.DataFrame([
        ("2026-10-10T05:00:00Z", "INFY", "Board Meeting Intimation", "to consider the financial results"),
        ("2026-10-16T10:39:00Z", "INFY", "Financial Result Updates", "submitted the financial results"),
        ("2026-10-16T10:50:00Z", "INFY", "Outcome of Board Meeting", "financial results for the quarter"),
        ("2026-10-17T06:00:00Z", "INFY", "Press Release", "results"),
        ("2026-07-17T08:00:00Z", "INFY", "Outcome of Board Meeting", "Outcome of Board Meeting held on 17-Jul-2026"),
        ("2026-03-02T08:00:00Z", "INFY", "Outcome of Board Meeting", "Outcome of Board Meeting held on 02-Mar-2026"),
        ("2026-10-20T08:00:00Z", "WIPRO", "Financial Result Updates", "financial results"),
    ], columns=["ts", "symbol", "title", "summary"])
    e = EM.from_filings(f, ["INFY"])
    # the intimation, the press release and the second filing of the same quarter do not count; a bare outcome
    # in July (results season, nothing surer near it) counts as unsure; one in March (not a results month) does not
    assert e.to_dict("records") == [{"symbol": "INFY", "ts_ist": "2026-07-17 13:30", "sure": False},
                                    {"symbol": "INFY", "ts_ist": "2026-10-16 16:09", "sure": True}]


def _t(date, rows):
    return pd.DataFrame([{"date": pd.Timestamp(date), "expiry": pd.Timestamp(e), "days": d, "atm_iv": iv, "atm_strike": k}
                         for e, d, iv, k in rows])


def test_priced_move_is_the_front_expirys_extra_variance_for_one_day():
    fwd, ev = 0.25 ** 2, 0.05 ** 2                   # a 25% forward vol and a 5% results-day move
    d1, d2 = 10, 38
    iv1 = math.sqrt((fwd * (d1 - 1) / 365 + ev) / (d1 / 365))   # both expiries hold the results day
    iv2 = math.sqrt((fwd * (d2 - 1) / 365 + ev) / (d2 / 365))
    t = _t("2026-10-16", [("2026-10-26", d1, iv1, 100), ("2026-11-23", d2, iv2, 100)])
    p = EM.priced_move(t, pd.Timestamp("2026-10-16"), pd.Timestamp("2026-10-19"))
    assert p["separable"] and abs(p["move"] - 0.05) < 1e-9 and abs(p["normal_day"] - 0.25 / math.sqrt(365)) < 1e-9
    # one expiry only: a normal trading day of the front's own vol stands in, marked as such
    q = EM.priced_move(t.iloc[:1], pd.Timestamp("2026-10-16"), pd.Timestamp("2026-10-19"))
    assert not q["separable"] and abs(q["move"] - iv1 / math.sqrt(252)) < 1e-12
    # an expiry that is gone by the results session is never the one read
    assert EM.priced_move(t, pd.Timestamp("2026-10-16"), pd.Timestamp("2026-10-27"))["front_expiry"] == "2026-11-23"


def _opt(rows):
    return pd.DataFrame([{"date": pd.Timestamp(d), "expiry": pd.Timestamp("2026-10-27"), "strike": 100.0, "kind": k, "close": c,
                          "settle": c, "contracts": 10} for d, k, c in rows])


def test_the_straddle_seller_keeps_the_premium_lost_by_the_same_strike():
    t = _t("2026-10-16", [("2026-10-27", 11, 0.40, 100.0), ("2026-11-24", 39, 0.30, 100.0)])
    t = pd.concat([t, _t("2026-10-19", [("2026-10-27", 8, 0.28, 105.0), ("2026-11-24", 36, 0.27, 105.0)])])
    opt = _opt([("2026-10-16", "CE", 4.0), ("2026-10-16", "PE", 4.0), ("2026-10-19", "CE", 6.5), ("2026-10-19", "PE", 0.5)])
    close = pd.Series([100.0, 100.0, 106.0], index=pd.to_datetime(["2026-10-15", "2026-10-16", "2026-10-19"]))
    ev = pd.DataFrame([{"symbol": "X", "ts_ist": "2026-10-16 17:00", "sure": True}])
    (r,) = EM.study(ev, close, t, opt, pd.Timestamp("2026-10-30"))
    assert r["before"] == "2026-10-16" and r["after"] == "2026-10-19" and abs(r["move"] - math.log(1.06)) < 1e-12
    assert r["straddle_sold"] == 8.0 and r["straddle_bought"] == 7.0 and abs(r["seller"] - 0.125) < 1e-12
    assert abs(r["iv_change"] - (0.28 - 0.40)) < 1e-12              # the same contract on both days
    # a split inside the window takes the event out
    assert EM.study(ev, close, t, opt, pd.Timestamp("2026-10-30"), actions=["2026-10-19"]) == []


def test_the_iv_change_never_compares_two_contracts_across_an_expiry():
    t = pd.concat([_t("2026-10-23", [("2026-10-27", 4, 0.50, 1.0), ("2026-11-24", 32, 0.30, 1.0)]),
                   _t("2026-10-26", [("2026-10-27", 1, 0.20, 1.0), ("2026-11-24", 29, 0.28, 1.0)]),
                   _t("2026-10-27", [("2026-10-27", 0, 0.90, 1.0), ("2026-11-24", 28, 0.27, 1.0)])])
    assert abs(EM.same_contract_iv_change(t, pd.Timestamp("2026-10-23"), pd.Timestamp("2026-10-26")) - (0.20 - 0.50)) < 1e-12
    # on the expiry day the expiring contract has no day left: the next one, on both days
    assert abs(EM.same_contract_iv_change(t, pd.Timestamp("2026-10-26"), pd.Timestamp("2026-10-27")) - (0.27 - 0.28)) < 1e-12


def test_summary_tests_against_the_normal_curves_fair_numbers():
    assert abs(EM.FAIR_BEAT - 0.3173) < 1e-4 and abs(EM.FAIR_MEDIAN - 0.6745) < 1e-4
    # 10 of 20 beating a fair 31.7% is unusual (exact binomial), 6 of 20 is not
    rows = [{"move": 0.1, "priced": 0.05, "ratio": 2.0, "separable": True, "seller": -0.5}] * 10 + \
           [{"move": 0.01, "priced": 0.05, "ratio": 0.2, "separable": False, "seller": 0.3}] * 10
    s = EM.summary(rows)
    assert s["beat"] == 0.5 and s["beat_p"] < 0.1 and s["clear_n"] == 10 and s["clear_beat"] == 1.0
    assert abs(s["seller_mean"] - (-0.1)) < 1e-12 and s["seller_win"] == 0.5 and s["seller_worst"] == -0.5
    assert s["seller_mean_lo"] <= s["seller_mean"] <= s["seller_mean_hi"]
    assert EM._binom_two_sided(6, 20, EM.FAIR_BEAT) > 0.5
    assert abs(EM._binom_two_sided(3, 5, 0.5) - 1.0) < 1e-12 and abs(EM._binom_two_sided(0, 5, 0.5) - 0.0625) < 1e-12


def test_the_committed_results_list_covers_every_stock_each_quarter():
    e = EM.load()
    assert set(e["symbol"]) == {s.symbol for s in U.STOCKS}
    t = pd.to_datetime(e["ts_ist"])
    assert t.min() < pd.Timestamp("2019-03-01") and t.max() > pd.Timestamp("2026-10-01")
    per = e.groupby("symbol").size()
    assert per.drop(["PAYTM"]).min() >= 25                      # PAYTM listed in Nov 2021
    assert e["sure"].mean() > 0.9
    assert not e.duplicated(["symbol", "ts_ist"]).any()


def test_newer_results_join_from_the_filings_and_old_ones_are_not_doubled(tmp_path):
    from marketlens.engine import build as B
    base = EM.load()
    last = pd.to_datetime(base.loc[base["symbol"] == "INFY", "ts_ist"]).max()
    new_day = (last + pd.Timedelta(days=90)).normalize() + pd.Timedelta(hours=11)          # 16:30 IST
    f = pd.DataFrame({"ts": [last.tz_localize("Asia/Kolkata").tz_convert("UTC") + pd.Timedelta(hours=2),
                             new_day.tz_localize("UTC")],
                      "symbol": ["INFY", "INFY"], "title": ["Financial Result Updates"] * 2, "summary": ["results"] * 2})
    f.to_parquet(tmp_path / "news_nse_2027.parquet")
    ev = B.results_events(tmp_path, say=lambda *_: None)
    assert len(ev) == len(base) + 1
    assert ev.iloc[-1].to_dict() == {"symbol": "INFY", "ts_ist": (new_day + pd.Timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d %H:%M"),
                                     "sure": True}
    # no corpus, or a broken one: the committed list alone
    assert len(B.results_events(None)) == len(base)
    (tmp_path / "news_nse_2028.parquet").write_text("not parquet")
    assert len(B.results_events(tmp_path, say=lambda *_: None)) == len(base)
