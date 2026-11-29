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
