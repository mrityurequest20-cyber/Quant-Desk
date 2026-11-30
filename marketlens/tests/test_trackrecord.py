"""The track record (engine/trackrecord.py): claims judged only after the split, with no look-ahead, and the verdicts
honest both ways: a claim built into synthetic data is found, and one that is not there is not."""
import numpy as np
import pandas as pd

from marketlens.engine import trackrecord as TR


def panel(n=1400, seed=0, iv_premium=0.03, pcr_edge=0.0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2020-01-01", periods=n)
    vol = 0.15 + 0.08 * np.abs(np.sin(np.arange(n) / 90))                   # slow, persistent vol regimes
    pcr = 0.9 + 0.3 * rng.standard_normal(n)
    r = vol / np.sqrt(252) * rng.standard_normal(n)
    for i in np.flatnonzero(pcr > np.quantile(pcr, 0.9)):                   # optionally: high PCR -> a rise over the next five days
        r[i + 1:i + 6] += pcr_edge / 5
    close = 10000 * np.exp(np.cumsum(r))
    return pd.DataFrame({"close": close, "iv30": vol + iv_premium, "pcr_oi": pcr}, index=idx)


def claims(res):
    return {c["id"]: c for c in res["claims"]}


def test_only_sessions_after_the_split_are_judged():
    res = TR.study({"A": panel()}, since=pd.Timestamp("2023-01-02"))
    assert res["first"] >= "2023-01-02" and res["instruments"] == 1


def test_a_built_in_volatility_premium_is_found_and_its_absence_is_not():
    rich = claims(TR.study({f"S{i}": panel(seed=i, iv_premium=0.04) for i in range(6)}, since=pd.Timestamp("2022-01-03")))
    fair = claims(TR.study({f"S{i}": panel(seed=i, iv_premium=-0.005) for i in range(6)}, since=pd.Timestamp("2022-01-03")))
    assert rich["vrp"]["verdict"] == "holds" and rich["vrp"]["share"] > 0.8
    assert fair["vrp"]["verdict"] != "holds"


def test_pcr_reads_as_no_signal_on_noise_and_as_a_signal_when_one_is_planted():
    noise = claims(TR.study({f"S{i}": panel(seed=i) for i in range(6)}, since=pd.Timestamp("2022-01-03")))
    assert noise["pcr_hi"]["verdict"] in ("holds", "too noisy to tell", "too few cases")   # never "does not hold" on noise
    planted = claims(TR.study({f"S{i}": panel(seed=i, pcr_edge=0.03) for i in range(6)}, since=pd.Timestamp("2022-01-03")))
    assert planted["pcr_hi"]["verdict"] == "does not hold" and planted["pcr_hi"]["share"] > noise["pcr_hi"]["share"]


def test_the_expected_move_is_calibrated_when_iv_is_the_true_vol():
    c = claims(TR.study({f"S{i}": panel(seed=i, iv_premium=0.0) for i in range(8)}, since=pd.Timestamp("2022-01-03")))["move"]
    assert abs(c["share"] - 0.6827) < 0.06 and c["verdict"] in ("holds", "too noisy to tell")   # never "wider/narrower"


def test_no_look_ahead_in_the_trailing_percentile():
    s = pd.Series(np.arange(300, dtype=float))
    a = TR._pct_rank(s)
    s2 = s.copy(); s2.iloc[250:] = -1e9                                       # changing the future cannot change the past
    assert a.iloc[:250].equals(TR._pct_rank(s2).iloc[:250])


def test_overlap_shrinks_the_effective_sample():
    assert abs(TR._share_test(60, 100, 0.5, 21)) < abs(TR._share_test(60, 100, 0.5, 1))
    assert TR._share_test(5, 10, 0.5) is None and TR._verdict(None, 1, 10) == "too few cases"


def test_instruments_pooled_on_the_same_dates_count_as_the_dates_not_the_rows():
    """200 stocks over 100 dates are not 20,000 independent cases: the z of the same share is the 100-date one."""
    many = TR._share_test(12000, 20000, 0.5, 1)
    capped = TR._share_test(12000, 20000, 0.5, 1, dates=100)
    alone = TR._share_test(60, 100, 0.5, 1)
    assert abs(capped - alone) < 1e-9 and many > 10 * capped


def test_a_no_signal_claim_holds_only_when_the_sample_can_show_it():
    """Failing to find a difference is not proof of none: the same share is "too noisy to tell" on a small sample and
    "holds" on a large one; a clear difference beyond the tolerance is the opposite of the claim."""
    small = TR._null_verdict(0.52, 0.5, 200, 1, 200, 0.05, ("lo", "hi"))
    large = TR._null_verdict(0.52, 0.5, 20000, 1, 20000, 0.05, ("lo", "hi"))
    off = TR._null_verdict(0.62, 0.5, 20000, 1, 20000, 0.05, ("lo", "hi"))
    pooled = TR._null_verdict(0.52, 0.5, 20000, 1, 100, 0.05, ("lo", "hi"))         # 200 stocks on 100 dates
    assert small[0] == "too noisy to tell" and large[0] == "holds" and off[0] == "hi" and pooled[0] == "too noisy to tell"
