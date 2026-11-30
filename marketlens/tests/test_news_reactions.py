"""News P2: the timing map and the reaction measures, on hand-computed panels."""
import numpy as np
import pandas as pd
import pytest

from marketlens.engine import vol as V

from marketlens.news import reactions as R

S = pd.bdate_range("2023-01-02", periods=120)          # sessions: weekdays


def ist(s):
    return pd.Timestamp(s, tz="Asia/Kolkata").tz_convert("UTC")


@pytest.mark.parametrize("when,q,expect", [
    ("2023-03-01 08:30", "exact", ("2023-02-28", "2023-03-01", False)),    # pre-open: that session
    ("2023-03-01 11:00", "exact", ("2023-02-28", "2023-03-01", True)),     # in session: flagged
    ("2023-03-01 18:22", "exact", ("2023-03-01", "2023-03-02", False)),    # after the close: the next session
    ("2023-03-04 10:00", "exact", ("2023-03-03", "2023-03-06", False)),    # a Saturday: Monday reacts
    ("2023-03-01 00:00", "day", ("2023-02-28", "2023-03-02", False)),      # a day stamp: two sessions
])
def test_window_maps_a_story_to_the_first_price_that_could_react(when, q, expect):
    b, e, ins = R.window(ist(when), q, S)
    assert (str(S[b].date()), str(S[e].date()), ins) == expect


def panel(close, iv=0.2, oi=None):
    p = pd.DataFrame({"close": close, "iv_front": iv, "rr25": 0.0, "beta_n": 1.5}, index=S)
    if oi is not None:
        p["fut_oi"] = oi
    return p


def test_abnormal_return_priced_move_iv_and_buildup():
    rng = np.random.default_rng(1)
    nifty = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(S)))), index=S)
    rs = 1.5 * np.log(nifty).diff().fillna(0) + rng.normal(0, 0.01, len(S))
    close = 50 * np.exp(np.cumsum(rs))
    i = S.get_loc(pd.Timestamp("2023-05-02"))
    close = pd.Series(close, index=S)
    close.iloc[i:] *= np.exp(0.06)                                           # a +6% abnormal jump on 2 May
    iv = pd.Series(0.25, index=S)
    iv.iloc[i:] = 0.30
    oi = pd.Series(1000.0, index=S)
    oi.iloc[i:] = 1200.0
    p = R.prepare(panel(close, iv, oi), nifty, is_index=False)
    out = R.react(p, nifty, ist("2023-05-02 08:00"), "exact", is_index=False)
    ret = np.log(close.iat[i] / close.iat[i - 1])
    ar = ret - 1.5 * np.log(nifty.iat[i] / nifty.iat[i - 1])
    assert out["ret"] == pytest.approx(ret) and out["ar"] == pytest.approx(ar)
    assert out["ar"] == pytest.approx(0.06 + rs.iat[i] - 1.5 * np.log(nifty).diff().iat[i], abs=1e-9)
    assert out["z"] > 3                                                       # six of its ~1% typical moves
    units = float(V.busy_days(S[i - 1], S[i])[0])                            # the front IV's trading clock
    assert out["vs_priced"] == pytest.approx(abs(ret) / (0.25 * np.sqrt(units / V.BYEAR)))
    assert out["d_iv"] == pytest.approx(0.05) and out["oi_chg"] == pytest.approx(0.2)
    assert out["buildup"] == ("long build-up" if ret > 0 else "short build-up")
    assert "drift5" in out


def test_index_is_its_own_market_and_missing_iv_is_left_out():
    close = pd.Series(np.linspace(100, 120, len(S)), index=S)
    p = R.prepare(panel(close, iv=np.nan), None, is_index=True)
    out = R.react(p, None, ist("2023-03-01 18:00"), "exact", is_index=True)
    assert out["ar"] == out["ret"] and "vs_priced" not in out and "d_iv" not in out


def test_reactions_one_row_per_story_and_instrument():
    close = pd.Series(np.linspace(100, 120, len(S)), index=S)
    panels = {"NIFTY": panel(close), "RELIANCE": panel(close * 2)}
    ev = pd.DataFrame({"id": ["a", "b"], "ts": [ist("2023-04-03 09:00"), ist("2030-01-01 09:00")], "ts_quality": ["exact", "exact"],
                       "targets": [["NIFTY", "RELIANCE", "TCS"], ["NIFTY"]]})
    out = R.reactions(ev, panels, {"NIFTY": "index", "RELIANCE": "stock"})
    assert list(zip(out["id"], out["symbol"])) == [("a", "NIFTY"), ("a", "RELIANCE")]     # TCS has no panel; b is in the future


def test_a_weekend_window_is_priced_as_one_session_and_two_light_days():
    """On the trading clock Friday-to-Monday is 1.4 units (a session and two weekend days at 0.2): more than a weekday
    night, much less than three sessions."""
    close = pd.Series(100.0, index=S)
    fri = next(d for d in S if d.dayofweek == 4 and d > S[80])
    j = S.get_loc(fri)
    close.iloc[j + 1:] = 102.0                                                # Monday's +2%
    p = R.prepare(panel(close, pd.Series(0.20, index=S), pd.Series(1000.0, index=S)), None, is_index=True)
    wk = R.react(p, None, ist(f"{fri.date()} 18:00"), "exact", is_index=True)
    assert S[j + 1].dayofweek == 0 and wk["n"] == 1
    assert wk["vs_priced"] == pytest.approx(np.log(1.02) / (0.20 * np.sqrt(1.4 / V.BYEAR)))


def test_each_instrument_carries_its_own_chance_of_a_big_window_from_its_own_past():
    """Fat-tailed returns (Student t, 3 df) do not cross 1.5 of their own standard deviations 13.4% of the time: the
    instrument's own rate is read from its past only, and it is what an event's big move is judged against."""
    L = pd.bdate_range("2021-01-04", periods=900)
    rng = np.random.default_rng(3)
    close = pd.Series(100 * np.exp(np.cumsum(0.01 * rng.standard_t(3, len(L)) / np.sqrt(3))), index=L)
    frame = pd.DataFrame({"close": close, "iv_front": 0.2, "fut_oi": 1000.0}, index=L)
    p = R.prepare(frame, None, is_index=True)
    late = p["chance_1"].dropna()
    assert len(late) > 600 and abs(late.iloc[-1] - 0.1336) > 0.02                   # not the normal curve's rate
    j = len(L) - 20
    out = R.react(p, None, ist(f"{L[j].date()} 18:00"), "exact", is_index=True)
    assert out["chance"] == pytest.approx(p["chance_1"].iat[j])                     # the rate known at the base close
    f2 = frame.copy()
    f2.iloc[j + 1:, 0] *= 1.5                                                        # the future cannot change it
    assert R.prepare(f2, None, True)["chance_1"].iat[j] == pytest.approx(p["chance_1"].iat[j])


def test_a_rising_index_carries_its_usual_share_of_rises_so_up_after_news_is_read_against_it():
    """An index with a drift rises in most five-session windows: that usual share travels with each reaction (from
    windows already closed at the base), so "up 60% of the time after this news" can be read as the base rate."""
    L = pd.bdate_range("2021-01-04", periods=700)
    rng = np.random.default_rng(5)
    close = pd.Series(100 * np.exp(np.cumsum(0.0015 + 0.01 * rng.standard_normal(len(L)))), index=L)
    frame = pd.DataFrame({"close": close, "iv_front": 0.2, "fut_oi": 1000.0}, index=L)
    p = R.prepare(frame, None, is_index=True)
    j = len(L) - 30
    out = R.react(p, None, ist(f"{L[j].date()} 18:00"), "exact", is_index=True)
    assert out["up5_base"] > 0.6 and out["up_base"] > 0.52
    f2 = frame.copy()
    f2.iloc[j + 1:, 0] *= 0.5                                                        # a crash after the base changes nothing
    assert R.react(R.prepare(f2, None, True), None, ist(f"{L[j].date()} 18:00"), "exact", True)["up5_base"] == pytest.approx(out["up5_base"])
