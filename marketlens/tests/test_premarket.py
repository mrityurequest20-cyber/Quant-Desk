"""The pre-market picture (engine/premarket.py, marketlens/premarket.py): the open, the day's size, the regime, and the
honest record on direction."""
import json
import math

import numpy as np
import pandas as pd

from marketlens import premarket as PMR
from marketlens.engine import premarket as PM


def test_gift_implied_gap_takes_the_carry_out():
    now = pd.Timestamp("2026-11-27 08:47", tz="Asia/Kolkata")
    s = PM.snapshot({}, {"close": 25000.0}, {"last": 25200.0, "expiry": "2026-12-27", "ts": "x"}, {}, now)
    T = 30 / 365
    fair = 25000 * math.exp((0.065 - 0.012) * T)
    assert math.isclose(s["gift"]["implied_gap"], 25200 / fair - 1, rel_tol=1e-9)
    assert math.isclose(s["gift"]["carry_pts"], fair - 25000, rel_tol=1e-9) and 100 < s["gift"]["carry_pts"] < 115


def test_cue_model_range_fill_and_the_honest_direction_line():
    model = {"gap_model": {"factors": ["es", "usvix"], "coef": [0.25, -0.001], "intercept": 0.0, "sign_out": 0.67, "sign_out_big": 0.82},
             "range": {"q10": 0.66, "q50": 1.09, "q90": 1.88, "over_1_5": 0.23},
             "gap_fill": {"up": {"n": 150, "filled": 0.29, "n_out": 29, "filled_out": 0.10}}, "direction_any_works": False}
    ctx = {"close": 25000.0, "exp_move": 0.01, "vix_rank": 0.5, "ivrv": 0.0, "events": [{"text": "US CPI", "impact": "High"}]}
    now = pd.Timestamp("2026-11-27 08:47", tz="Asia/Kolkata")
    s = PM.snapshot(model, ctx, {"last": 25400.0, "expiry": "2026-11-27", "ts": "x"}, {"es": 0.01, "usvix": -1.0}, now)
    assert math.isclose(s["cue_gap"]["gap"], 0.25 * 0.01 + 0.001, rel_tol=1e-9)
    assert math.isclose(s["range"]["typical_pts"], 25400 * 0.01 * 1.09, rel_tol=1e-6)        # around the implied open
    assert s["fill"]["dir"] == "up" and s["regime"]["kind"] == "normal"
    assert any("nothing known before the open has predicted it" in l for l in s["lines"])
    small = PM.snapshot(model, ctx, {"last": 25010.0, "expiry": "2026-11-27", "ts": "x"}, {}, now)
    assert "fill" not in small and "cue_gap" not in small                                     # a small gap; no cues read


def test_regime_labels():
    assert PM.regime(0.9, 0.0, 0)["kind"] == "stressed" and PM.regime(0.2, 0.0, 0)["kind"] == "calm"
    assert PM.regime(0.2, 0.0, 1)["kind"] == "normal" and PM.regime(0.5, 0.06, 0)["kind"] == "stressed"
    rule = PM.regime(0.5, 0.0, 0)["rule"]                         # the published rule says what the code does
    assert "80th" in rule and "5 vol points" in rule and "30th" in rule and "two or more" in rule
    ev = PM.regime(0.63, 0.0, 2)                                  # a busy calendar, calm fear: the label says which (4 Dec 2026)
    assert ev["kind"] == "stressed" and ev["why"] == "2 high-importance events fall today; fear itself is in its usual range (India VIX at the 63rd percentile)"
    assert PM.regime(0.9, 0.0, 0)["why"] == "India VIX is high (90th percentile of its year)"
    assert PM.regime(0.81, 0, 0)["kind"] == "stressed" and PM.regime(0.29, 0, 0)["kind"] == "calm" and PM.regime(0.5, 0.051, 0)["kind"] == "stressed"


def test_factor_record_finds_a_real_factor_and_calls_noise_a_coin_flip():
    rng = np.random.default_rng(3)
    idx = pd.bdate_range("2019-01-01", "2026-11-27")
    real = rng.normal(size=len(idx))
    d = pd.DataFrame({"real": real, "noise": rng.normal(size=len(idx)), "oc": 0.6 * real + rng.normal(size=len(idx))}, index=idx)
    assert PM.factor_record(d, "real", "oc")["works"] is True
    assert PM.factor_record(d, "noise", "oc")["works"] is False


def test_study_fits_the_gap_on_us_futures_out_of_sample():
    rng = np.random.default_rng(5)
    idx = pd.bdate_range("2019-01-01", "2026-11-26")
    es = rng.normal(0, 0.01, len(idx) + 1)
    us = pd.Series(100 * np.exp(np.cumsum(es)), index=pd.bdate_range("2018-12-31", periods=len(idx) + 1))
    es_before = np.nan_to_num(np.log(us).diff().values[:-1])             # the US bar dated the day before each session
    gap = 0.3 * es_before + rng.normal(0, 0.002, len(idx))
    oc = rng.normal(0, 0.008, len(idx))                                   # the day after the open: pure noise
    close = 10000 * np.exp(np.cumsum(np.log1p(gap) + np.log1p(oc)))
    prev = np.r_[10000.0, close[:-1]]
    opn = prev * (1 + gap)
    nf = pd.DataFrame({"open": opn, "high": np.maximum(opn, close) * 1.004, "low": np.minimum(opn, close) * 0.996, "close": close}, index=idx)
    glob = pd.DataFrame({"date": us.index, "ticker": "ES=F", "close": us.values})
    panel = pd.DataFrame({"iv_front": 0.15, "iv30": 0.15, "rv21": 0.14, "pcr_oi": 1.0, "basis": 0.001}, index=idx)
    m = PM.study(nf, panel, glob, None, idx[-1])
    assert m["gap_model"]["factors"] == ["es"] and 0.25 < m["gap_model"]["coef"][0] < 0.35
    assert m["gap_model"]["corr_out"] > 0.7 and m["direction_any_works"] is False
    assert m["range"]["q50"] > 0 and {"up", "down"} >= set(m["gap_fill"])


def test_cues_are_read_as_the_model_was_fitted_and_the_morning_run_skips_holidays(tmp_path):
    today = pd.Timestamp("2026-11-27")
    us = pd.Series([100.0, 101.0, 999.0], index=pd.to_datetime(["2026-11-25", "2026-11-26", "2026-11-27"]))  # a bar dated today is ignored for the US
    asia = pd.Series([200.0, 202.0], index=pd.to_datetime(["2026-11-26", "2026-11-27"]))                     # Asia: today counts
    c = PMR.cue_changes({"ES=F": us, "^N225": asia}, today)
    assert math.isclose(c["es"], math.log(101 / 100)) and math.isclose(c["n225"], math.log(202 / 200)) and c["dxy"] is None
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "premarket_model.json").write_text(json.dumps({"model": {}, "ctx": {"close": 25000.0, "next_session": "2026-11-27"}}))
    gift = {"last": 25100.0, "expiry": "2026-12-29", "ts": "x"}
    assert PMR.run(tmp_path, now=pd.Timestamp("2026-11-26 08:47", tz="Asia/Kolkata"), gift=gift, closes={}) is None
    snap = PMR.run(tmp_path, now=pd.Timestamp("2026-11-27 08:47", tz="Asia/Kolkata"), gift=gift, closes={"ES=F": us})
    assert snap and json.loads((tmp_path / "data" / "premarket.json").read_text())["gift"]["last"] == 25100.0


def test_a_site_rebuild_keeps_todays_premarket_brief_and_only_todays(tmp_path):
    """30 Nov 2026: a 10:19 IST rebuild of the site wiped the 09:11 brief, which the morning job writes straight to the published site.
    The rebuild now carries today's over; yesterday's stays behind, and a brief the new build made itself is never overwritten."""
    import json
    import pandas as pd
    from marketlens import premarket as MP
    now = pd.Timestamp("2026-11-30 10:19", tz="Asia/Kolkata")
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"asof": "2026-11-30 09:11 IST", "lines": ["x"]}))
    site = tmp_path / "site"
    assert MP.keep(old, site, now) and json.loads((site / "data" / "premarket.json").read_text())["asof"] == "2026-11-30 09:11 IST"
    other = tmp_path / "site2"
    old.write_text(json.dumps({"asof": "2026-11-27 09:11 IST"}))
    assert not MP.keep(old, other, now) and not (other / "data" / "premarket.json").exists()
    old.write_text(json.dumps({"asof": "2026-11-30 09:14 IST"}))
    assert not MP.keep(old, site, now)                                           # the site already has one: never overwritten
    assert not MP.keep(tmp_path / "missing.json", tmp_path / "s3", now)
    old.write_text("not json")
    assert not MP.keep(old, tmp_path / "s4", now)
