import pytest
"""The event library (news/eventlib.py): one event per kind, instrument and day; macro news without a named instrument is
NIFTY's; a kind of news that is followed by big moves is found, one that is not is not; IV crush and the view score."""
import json

import numpy as np
import pandas as pd

from marketlens.news import eventlib as EL


def panel(n=900, seed=0, shocks=(), iv_drop=()):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2021-01-01", periods=n)
    r = 0.01 * rng.standard_normal(n)
    iv = np.full(n, 0.25)
    for d in shocks:
        r[idx.get_loc(d)] += 0.06 * (1 if rng.random() > 0.5 else -1)
    for d in iv_drop:
        iv[idx.get_loc(d):] -= 0.0                                   # level unchanged after: a one-day crush, then back
        iv[idx.get_loc(d)] = 0.18
    return pd.DataFrame({"close": 1000 * np.exp(np.cumsum(r)), "iv_front": iv}, index=idx)


def story(i, day, title, sym="NIFTY"):
    return {"id": f"s{i}", "ts": pd.Timestamp(day, tz="Asia/Kolkata").tz_convert("UTC") + pd.Timedelta(hours=11) - pd.Timedelta(hours=5.5),
            "ts_quality": "exact", "source": "gnews", "kind": "headline", "symbol": sym, "title": title, "summary": "", "publisher": "x", "query": "", "link": ""}


def lab(i, et, targets, imp="high", view="unclear", rel=True, mr=False):
    return {"id": f"s{i}", "relevant": rel, "event_type": et, "market_report": mr, "scheduled": False, "surprise": "none", "novelty": "new",
            "importance": imp, "targets": [{"symbol": t, "role": "primary", "view": view} for t in targets], "channels": []}


def test_a_kind_of_news_followed_by_big_moves_is_found_and_a_quiet_one_is_not():
    days = pd.bdate_range("2021-06-01", periods=600)[::20][:25]
    quiet = pd.bdate_range("2021-06-08", periods=600)[::20][:25]
    p = {"RELIANCE": panel(shocks=list(days), iv_drop=list(days)), "NIFTY": panel(seed=1)}
    st, lb = [], []
    for k, d in enumerate(days):
        st.append(story(k, d, f"Reliance results {k}", "RELIANCE")); lb.append(lab(k, "results", ["RELIANCE"]))
    for k, d in enumerate(quiet, start=100):
        st.append(story(k, d, f"Reliance launches product {k}", "RELIANCE")); lb.append(lab(k, "product_launch", ["RELIANCE"]))
    lib = EL.build(pd.DataFrame(st), pd.DataFrame(lb).set_index("id").assign(by="haiku"), p, {"RELIANCE": "stock", "NIFTY": "index"})
    g = {(x["event_type"], x["symbol"]): x for x in lib["groups"]}
    assert g[("results", "RELIANCE")]["notable"] and g[("results", "RELIANCE")]["big"] > 0.8
    assert g[("results", "RELIANCE")]["d_iv"] < -0.05                 # the IV crush on results days
    assert not g[("product_launch", "RELIANCE")]["notable"]
    assert ("results", "STOCKS") in g


def test_one_event_per_kind_instrument_and_day_and_macro_news_is_niftys():
    st = pd.DataFrame([story(1, "2022-03-02", "RBI cuts repo"), story(2, "2022-03-02", "RBI cuts repo rate by 25bp"),
                       story(3, "2022-03-02", "Columnist on RBI"), story(4, "2022-03-03", "Sensex rallies 800 points")])
    lb = pd.DataFrame([lab(1, "rbi_policy", [], imp="critical"), lab(2, "rbi_policy", [], imp="high"),
                       lab(3, "opinion_explainer", ["NIFTY"]), lab(4, "rbi_policy", ["NIFTY"], mr=True)]).set_index("id")
    ev = EL.events(st, lb, {"NIFTY", "BANKNIFTY"})
    assert list(ev["id"]) == ["s1"] and list(ev["symbol"]) == ["NIFTY"]     # one RBI event (the critical one), the column and the wrap left out


def test_load_labels_prefers_opus_then_haiku_then_the_student(tmp_path):
    for name, et in (("labels_student.jsonl", "other"), ("labels_haiku.jsonl", "results"), ("labels_opus.jsonl", "guidance_outlook")):
        (tmp_path / name).write_text(json.dumps({"id": "a", "event_type": et}) + "\n" + json.dumps({"id": name[:4], "event_type": et}) + "\n")
    L = EL.load_labels(tmp_path)
    assert L.loc["a", "event_type"] == "guidance_outlook" and L.loc["a", "by"] == "opus"
    assert L.loc["labe", "by"] == "opus" and len(L) == 2


def test_the_view_score_compares_the_texts_direction_with_what_followed():
    rng = np.random.default_rng(3)
    p = {"NIFTY": panel(seed=4)}
    days = pd.bdate_range("2021-06-01", periods=400)[::5][:60]
    st, lb = [], []
    for k, d in enumerate(days):
        nxt = p["NIFTY"].index[p["NIFTY"].index.get_loc(d)]
        up = p["NIFTY"]["close"].shift(-0).loc[nxt] > p["NIFTY"]["close"].shift(1).loc[nxt]
        st.append(story(k, d, f"Fed news {k}")); lb.append(lab(k, "fed_us_rates", ["NIFTY"], view="up" if up else "down"))
    lib = EL.build(pd.DataFrame(st), pd.DataFrame(lb).set_index("id").assign(by="haiku"), p, {"NIFTY": "index"})
    assert lib["view_score"]["all"]["n"] >= 12 and 0 <= lib["view_score"]["all"]["hit"] <= 1


def test_benjamini_hochberg_keeps_the_real_finding_and_drops_the_lucky_ones():
    rng = np.random.default_rng(7)
    ps = list(rng.uniform(size=300)) + [1e-7]
    keep = EL.bh(ps)
    assert keep[-1] and sum(keep) == 1                         # 300 noise p-values: ~15 below 0.05 raw, none survive
    assert sum(p < 0.05 for p in ps) > 5
    assert EL.bh([]) == []


def test_many_kinds_of_noise_news_none_is_called_notable_after_the_correction():
    p = {"RELIANCE": panel(seed=3), "NIFTY": panel(seed=4)}
    all_days = pd.bdate_range("2021-06-01", periods=600)
    rng = np.random.default_rng(11)
    st, lb, k = [], [], 0
    for kind in range(40):
        for d in rng.choice(len(all_days), 20, replace=False):
            st.append(story(k, all_days[d], f"noise {kind} {k}", "RELIANCE")); lb.append(lab(k, f"kind{kind}", ["RELIANCE"])); k += 1
    lib = EL.build(pd.DataFrame(st), pd.DataFrame(lb).set_index("id").assign(by="haiku"), p, {"RELIANCE": "stock", "NIFTY": "index"})
    assert lib["tested"] >= 40 and lib["notable"] == 0
    assert all(0 <= g["p"] <= 1 for g in lib["groups"])


def test_scheduled_kinds_are_flagged_and_the_clean_subset_keeps_only_exact_times_outside_market_hours():
    days = pd.bdate_range("2021-06-01", periods=600)[::20][:28]
    p = {"RELIANCE": panel(shocks=[d + pd.offsets.BDay(1) for d in days[:14]] + list(days[14:])), "NIFTY": panel(seed=1)}
    st, lb = [], []
    for k, d in enumerate(days):
        s = story(k, d, f"Reliance results {k}", "RELIANCE")
        if k < 14:                                              # filed at 18:00 IST: reacts the next session, the shock day
            s["ts"] = (pd.Timestamp(d) + pd.Timedelta(hours=18)).tz_localize("Asia/Kolkata").tz_convert("UTC")
        elif k < 18:                                            # exact, but at noon: in session, so not clean
            s["ts"] = (pd.Timestamp(d) + pd.Timedelta(hours=12)).tz_localize("Asia/Kolkata").tz_convert("UTC")
        else:                                                   # date-only headlines
            s["ts_quality"] = "day"
        st.append(s)
        lb.append({**lab(k, "results", ["RELIANCE"]), "scheduled": True})
    lib = EL.build(pd.DataFrame(st), pd.DataFrame(lb).set_index("id").assign(by="haiku"), p, {"RELIANCE": "stock", "NIFTY": "index"})
    g = {(x["event_type"], x["symbol"]): x for x in lib["groups"]}[("results", "RELIANCE")]
    assert g["scheduled"] and g["sched_share"] == 1.0
    assert g["exact_n"] == 14 and g["clean"]["n"] == 14 and g["clean"]["big"] > 0.8 and g["clean"]["notable"]
    assert lib["today"][0]["record"]["scheduled"] is True and "clean" in lib["today"][0]["record"]


def test_a_days_cluster_takes_its_time_from_the_exchange_filing_when_there_is_one():
    head = story(1, "2022-05-10", "Infosys Q4: profit rises", "INFY") | {"ts_quality": "day"}
    filing = story(2, "2022-05-10", "Outcome of board meeting", "INFY")
    filing["ts"] = (pd.Timestamp("2022-05-10") + pd.Timedelta(hours=17, minutes=40)).tz_localize("Asia/Kolkata").tz_convert("UTC")
    lb = pd.DataFrame([lab(1, "results", ["INFY"], imp="high"), lab(2, "results", ["INFY"], imp="medium")]).set_index("id")
    ev = EL.events(pd.DataFrame([head, filing]), lb, {"INFY"})
    assert len(ev) == 1 and ev.loc[0, "id"] == "s1"                     # the more important story stands for it
    assert ev.loc[0, "ts_quality"] == "exact" and ev.loc[0, "ts"] == filing["ts"]    # timed by the filing


def test_a_deep_students_own_sure_verdict_decides_and_the_linear_conf_rule_stays_for_the_rest():
    st = pd.DataFrame([story(k, f"2022-0{k}-02", f"Reliance results {k}", "RELIANCE") for k in range(1, 5)])
    lb = pd.DataFrame([lab(k, "results", ["RELIANCE"]) for k in range(1, 5)]).set_index("id")
    lb["conf"] = [0.9, 0.9, 0.3, None]                          # s1 deep sure, s2 deep unsure (high conf), s3 linear unsure, s4 Claude
    lb["sure"] = [True, False, None, None]
    ev = EL.events(st, lb, {"RELIANCE"})
    assert sorted(ev["id"]) == ["s1", "s4"]


def test_a_group_is_judged_against_its_own_instruments_chance_not_the_normal_curves():
    """20% big moves on instruments that move big 20% of ordinary days is nothing; on instruments at 8% it is."""
    import numpy as np
    import pandas as pd
    z = np.array([2.0] * 20 + [0.1] * 80)
    g = pd.DataFrame({"z": z, "ar": z / 100, "drift5": 0.0, "vs_priced": 1.0, "base": "2025-01-01", "chance": 0.20, "scheduled": False})
    lo = g.assign(chance=0.08)
    assert EL._stats(g)["chance"] == pytest.approx(0.20) and EL._stats(g)["p"] > 0.4
    assert EL._stats(lo)["p"] < 0.001
    assert EL.chance_of(g.drop(columns="chance")) == EL.CHANCE                       # no rate carried: the normal curve
