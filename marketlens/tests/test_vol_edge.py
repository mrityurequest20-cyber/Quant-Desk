"""The vol-edge study's building blocks (research/vol_edge.py): no look-ahead, event windows, and the maths."""
import numpy as np
import pandas as pd

from marketlens.research import vol_edge as VE


def test_trailing_rank_uses_only_the_past():
    x = pd.Series(np.arange(300, dtype=float))
    r = VE.trailing_rank(x, n=252, min_n=126)
    assert np.isnan(r.iat[125]) and r.iat[126] == 1.0          # higher than all 126 before it
    y = x.copy()
    y.iloc[200:] = -1.0                                         # changing the future does not change the past
    assert VE.trailing_rank(y, n=252, min_n=126).iloc[:200].equals(r.iloc[:200])


def test_event_window_is_after_todays_close_up_to_the_expiry():
    idx = pd.to_datetime(["2025-01-06", "2025-01-07", "2025-01-08", "2025-01-09"])
    df = pd.DataFrame({"expiry": pd.to_datetime(["2025-01-09"] * 4)}, index=idx)
    evs = [(pd.Timestamp("2025-01-08"), False)]                 # during market hours on the 8th
    assert VE.event_flag(df, evs).tolist() == [1, 1, 0, 0]       # on the 8th itself it is already in the close
    evs = [(pd.Timestamp("2025-01-08"), True)]                  # after the close on the 8th
    assert VE.event_flag(df, evs).tolist() == [1, 1, 1, 0]
    assert VE.event_flag(df, [(pd.Timestamp("2025-01-10"), False)]).tolist() == [0, 0, 0, 0]   # after expiry


def test_logistic_recovers_a_known_slope_with_an_offset():
    rng = np.random.default_rng(1)
    x = rng.normal(size=20000)
    off = np.full_like(x, 0.4)
    p = 1 / (1 + np.exp(-(off - 0.2 + 0.8 * x)))
    y = (rng.random(x.size) < p).astype(float)
    b = VE.fit_logit(np.column_stack([np.ones_like(x), x]), y, off)
    assert abs(b[0] + 0.2) < 0.06 and abs(b[1] - 0.8) < 0.06


def test_newey_west_t_is_wider_for_overlapping_series():
    rng = np.random.default_rng(2)
    e = rng.normal(size=3000)
    iid = 0.05 + e
    ov = 0.05 + pd.Series(e).rolling(21).mean().dropna().to_numpy() * np.sqrt(21)   # 21-day overlap, same variance
    t_iid, t_ov = VE.newey_west_t(iid, 0), VE.newey_west_t(ov, 21)
    assert abs(t_iid - iid.mean() / (iid.std() / np.sqrt(iid.size))) < 0.01
    assert abs(t_ov) < 0.5 * abs(VE.newey_west_t(ov, 0))       # ignoring the overlap would overstate it


def test_qlike_is_zero_for_a_perfect_forecast_and_penalises_under_forecasting_more():
    assert VE.qlike(np.array([0.04]), np.array([0.04]))[0] == 0
    assert VE.qlike(np.array([0.04]), np.array([0.02]))[0] > VE.qlike(np.array([0.04]), np.array([0.08]))[0]


def test_buckets_match_the_scorecards():
    b = VE.bucket_of(pd.Series([1, 3, 4, 8, 9, 20, 21, 45, 46]))
    assert b.tolist()[:8] == ["1-3", "1-3", "4-8", "4-8", "9-20", "9-20", "21-45", "21-45"] and pd.isna(b.iat[8])


def test_the_baseline_is_what_the_lens_shows():
    tr = pd.DataFrame({"symbol": ["A"] * 150 + ["A"] * 10 + ["B"] * 120,
                       "bucket": ["1-3"] * 150 + ["9-20"] * 10 + ["1-3"] * 120,
                       "inside": [1.0] * 90 + [0.0] * 60 + [1.0] * 10 + [0.0] * 120})
    x = pd.DataFrame({"symbol": ["A", "A", "C"], "bucket": ["1-3", "9-20", "1-3"]})
    p = VE.baseline(tr, x)
    assert p.iat[0] == 0.6                                     # the bucket, with 150 cases
    assert abs(p.iat[1] - 100 / 160) < 1e-12                   # 10 cases: the instrument's all-horizon rate, never 1.0
    assert abs(p.iat[2] - 100 / 280) < 1e-12                   # no history: the group's rate
