import pytest


def test_the_trading_clock_takes_the_weekend_out_of_front_week_iv_and_leaves_a_month_alone():
    """Calendar IV read on a Friday for a Tuesday expiry spreads its variance over two dead days: restated on the
    trading clock it is ~13% higher, on a Monday for the next Tuesday ~2% lower; over a year of 30-day windows the
    two clocks agree on average."""
    import numpy as np
    import pandas as pd
    from marketlens.engine import vol as V
    fri, tue = pd.Timestamp("2026-11-27"), pd.Timestamp("2026-12-01")
    assert V.busy_days(fri, tue)[0] == 2.4
    f = V.trading_iv([0.12, 0.12], [fri, pd.Timestamp("2026-11-30")], [tue, pd.Timestamp("2026-12-08")]) / 0.12
    assert 1.12 < f[0] < 1.15 and 0.97 < f[1] < 0.99
    d = pd.date_range("2025-01-01", "2025-12-31")
    assert abs(np.mean(V.trading_iv(np.full(len(d), 0.12), d, d + pd.Timedelta(days=30)) / 0.12) - 1) < 0.003
    assert V.session_move(0.2) == 0.2 * np.sqrt(1 / V.BYEAR)


def test_the_basis_leaves_an_implied_yield_of_the_funding_rate_less_the_carry():
    """A future 30 days out at a 5% annualised carry over spot leaves 6.5% - 5% = 1.5% for dividends (an index's yield)."""
    import numpy as np
    import pandas as pd
    from marketlens.engine import positioning as P
    d, e = pd.Timestamp("2026-11-30"), pd.Timestamp("2026-12-30")
    fut = 1000 * np.exp(0.05 * 30 / 365)
    opt = pd.DataFrame([{"date": d, "expiry": e, "kind": "FUT", "close": fut, "settle": fut, "oi": 100.0, "contracts": 10.0}])
    r = P.futures_months(opt, pd.Series({d: 1000.0}), d)[0]
    assert r["carry"] == pytest.approx(0.05) and r["yield_implied"] == pytest.approx(0.015)


def test_spike_finds_one_big_day_and_the_month_without_it():
    import numpy as np
    import pandas as pd
    from marketlens.engine import vol as V
    idx = pd.bdate_range("2026-11-02", periods=21)
    calm = pd.Series(np.tile([0.004, -0.004], 11)[:21], index=idx)
    assert V.spike(calm)["spiked"] is False
    big = calm.copy()
    big.iloc[19] = 0.03
    sp = V.spike(big)
    assert sp["spiked"] and sp["date"] == str(idx[19].date()) and sp["share"] > 0.5
    assert abs(sp["move"] - np.expm1(0.03)) < 1e-12
    assert abs(sp["rv_ex"] - big.drop(idx[19]).std() * np.sqrt(252)) < 1e-12 and sp["rv_ex"] < big.std() * np.sqrt(252)
    assert V.spike(big.head(10)) is None


def test_vrp_card_warns_when_one_day_makes_the_month():
    from marketlens.engine import narrative as N
    sp = {"date": "2026-11-30", "move": 0.021, "share": 0.45, "rv_ex": 0.12, "spiked": True}
    c = N.vrp_card("NIFTY", 0.14, 0.18, 0.2, 0.8, "2019", sp)
    assert "price less movement" in c["simple"] and "2026-11-30 (+2.1%)" in c["simple"] and "45%" in c["simple"] and "options price more than it moved" in c["simple"]
    assert "cheap" not in c["simple"] and "dear" not in c["simple"]
    assert "one day" not in N.vrp_card("NIFTY", 0.14, 0.18, 0.2, 0.8, "2019", dict(sp, spiked=False))["simple"]


def test_beat_share_uses_the_bucket_for_days_to_expiry():
    from marketlens.engine.build import beat_share
    sc = {"inside_all": 0.7, "buckets": [{"bucket": "1-3 days", "inside": 0.6}, {"bucket": "4-8 days", "inside": 0.75}]}
    assert abs(beat_share(sc, 5) - 0.25) < 1e-12 and abs(beat_share(sc, 2) - 0.4) < 1e-12
    assert abs(beat_share(sc, 30) - 0.3) < 1e-12 and beat_share({}, 5) is None
