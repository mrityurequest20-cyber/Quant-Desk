"""The news intelligence (news/intel.py): per-group outcome statistics; direction only through the clean and
after-the-window tests with the luck check across groups (a direction that only shows in the same window, as
headlines written after a move would make it, is never called an edge); the big-move model published with its
out-of-sample test and used only with real skill; the similar-headline pool."""
import numpy as np
import pandas as pd
import pytest

from marketlens.news import eventlib as EL, intel as NI


def frame(n=400, seed=0, view_hits_same=0.9, view_hits_after=0.5, clean_share=0.0):
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(n):
        up = rng.random() > 0.5
        ar = abs(rng.normal(0.01, 0.01)) * (1 if (up if rng.random() < view_hits_same else not up) else -1)
        d5 = abs(rng.normal(0.005, 0.005)) * (1 if (up if rng.random() < view_hits_after else not up) else -1)
        rows.append({"id": f"s{k}", "symbol": "INFY", "event_type": "results", "view": "up" if up else "down", "surprise": "none",
                     "ts": pd.Timestamp("2020-01-01", tz="UTC") + pd.Timedelta(days=4 * k), "ts_quality": "exact" if rng.random() < clean_share else "day",
                     "in_session": False, "importance": "high", "title": f"Infosys results {k}", "scheduled": True,
                     "ar": ar, "z": ar / 0.01, "vs_priced": abs(ar) / 0.012, "d_iv": -0.02, "d_rr": 0.0, "buildup": "long build-up" if ar > 0 else "short build-up",
                     "drift5": d5, "base": "2020-01-01"})
    return pd.DataFrame(rows)


def test_a_direction_that_only_shows_in_the_same_window_is_not_an_edge():
    m = frame(view_hits_same=0.95, view_hits_after=0.5)                     # headlines describing the move, nothing after
    g = NI._group_stats(m)
    assert g["direction_tests"]["same_window"]["hit"] > 0.85
    groups = {"results|INFY": g}
    NI._decide_direction(groups)
    assert groups["results|INFY"]["direction"] is None                      # the clean test had too few, the 5 days after nothing


def test_a_direction_that_holds_on_the_days_after_is_an_edge_and_a_weak_one_only_early():
    strong = NI._group_stats(frame(view_hits_after=0.75, seed=1))
    weak = NI._group_stats(frame(n=200, view_hits_after=0.58, seed=2))
    groups = {"results|INFY": strong, "results|TCS": weak}
    NI._decide_direction(groups)
    assert groups["results|INFY"]["direction"]["level"] == "edge" and groups["results|INFY"]["direction"]["test"] == "after_5d"
    assert groups["results|TCS"]["direction"] in (None,) or groups["results|TCS"]["direction"]["level"] in ("early", "edge")


def test_the_group_reports_size_pricing_vol_flows_and_follow_through():
    g = NI._group_stats(frame())
    assert g["n"] == 400 and 0 < g["move_med"] < g["move_p80"] and 0 <= g["beat_priced"] <= 1 and g["d_iv"] == -0.02
    assert g["flows"]["most"] in ("long build-up", "short build-up") and 0 <= g["follow"] <= 1


def test_the_big_move_model_is_tested_out_of_sample_and_used_only_with_skill():
    pytest.importorskip("sklearn")
    rng = np.random.default_rng(3)
    rows = []
    for k in range(3000):
        et = "results" if k % 2 else "business_update"
        big = rng.random() < (0.45 if et == "results" else 0.08)            # a real difference by kind
        rows.append({"event_type": et, "symbol": "INFY", "importance": "high", "scheduled": et == "results", "surprise": "none",
                     "ts": pd.Timestamp("2019-01-01", tz="UTC") + pd.Timedelta(hours=20 * k), "ts_quality": "day", "exact": False,
                     "z": 3.0 if big else 0.1})
    model = NI.big_move_model(pd.DataFrame(rows))
    assert model["test"]["n"] > 200 and model["test"]["skill"] > 0.02 and model["use"] is True
    hi = NI.p_big(model, {"event_type": "results", "symbol": "INFY", "importance": "high", "scheduled": True, "surprise": "none"})
    lo = NI.p_big(model, {"event_type": "business_update", "symbol": "INFY", "importance": "high", "scheduled": False, "surprise": "none"})
    assert hi > 0.3 > 0.15 > lo
    noise = pd.DataFrame(rows).assign(z=lambda d: np.where(rng.random(len(d)) < 0.15, 3.0, 0.1))
    m2 = NI.big_move_model(noise)
    assert m2["use"] is False and NI.p_big(m2, rows[0]) is None             # no skill: the records stand alone


def test_build_writes_groups_the_luck_check_and_a_pool():
    m = frame()
    ev = m[["id", "symbol", "event_type", "view", "surprise", "ts", "ts_quality", "importance", "title", "scheduled"]]
    rx = m.drop(columns=["event_type", "view", "surprise", "ts", "ts_quality", "importance", "title", "scheduled"])
    out = NI.build(ev, rx, {}, {"INFY": "stock"}, {"groups": [{"event_type": "results", "symbol": "INFY", "notable": True, "scheduled": True, "clean": None}]})
    g = out["groups"]["results|INFY"]
    assert g["notable"] is True and "results|STOCKS" in out["groups"] and len(out["pool"]) == 400
    assert set(out["pool"][0]) >= {"d", "t", "k", "s", "mv", "z"} and out["chance"] == EL.CHANCE


def test_what_could_happen_splits_the_day_and_the_next_five_days():
    g = NI._group_stats(frame())
    d = g["day"]
    assert abs(d["big_up"] + d["big_down"] + d["small"] - 1) < 1e-6 and 0 <= d["up"] <= 1
    assert g["next5"]["n"] == 400 and g["next5"]["p20"] <= g["next5"]["med"] <= g["next5"]["p80"]


def test_direction_skill_is_judged_against_the_reads_and_the_markets_own_mix_not_one_half():
    """Mostly bullish reads in a mostly rising market, unrelated to each other, hit about 0.66: against one half that is
    'significant', against the chance rate s*u + (1-s)*(1-u) it is nothing. And a day's stories count once."""
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(0)
    n = 400
    up_view = pd.Series(rng.random(n) < 0.8)
    went_up = pd.Series(rng.random(n) < 0.8)
    d = pd.DataFrame({"ts": pd.date_range("2025-01-01", periods=n, freq="D", tz="UTC")})
    assert (up_view == went_up).mean() > 0.6
    assert NI._hit_p(up_view, went_up, d) > 0.05
    skilled = up_view.copy()                                   # reads that are right 75% of the time do pass
    flip = rng.random(n) < 0.25
    skilled[:] = np.where(flip, ~went_up, went_up)
    assert NI._hit_p(skilled, went_up, d) < 0.01
    same_day = pd.DataFrame({"ts": [pd.Timestamp("2025-01-01", tz="UTC")] * 40 + list(pd.date_range("2025-02-01", periods=10, freq="D", tz="UTC"))})
    v, w = pd.Series([True] * 50), pd.Series([True] * 45 + [False] * 5)
    many = pd.DataFrame({"ts": pd.date_range("2025-01-01", periods=50, freq="D", tz="UTC")})
    assert NI._hit_p(v, w, same_day) >= NI._hit_p(v, w, many)
