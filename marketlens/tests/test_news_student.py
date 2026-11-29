"""The news student (news/student.py): learns the teacher's labels and reproduces them in the teacher's own schema, is graded
on stories it never saw, and only ships if it agrees with Opus nearly as well as Haiku does."""
import random

import pandas as pd
import pytest

pytest.importorskip("sklearn")

from marketlens.news import label as NL, student as SM

KINDS = [
    # (headline template, event_type, channels, targets, view, importance, scheduled)
    ("RBI cuts repo rate by 25 bps to {n}%", "rbi_policy", [("rbi_rates", "down")], ["NIFTY", "BANKNIFTY"], "up", "high", True),
    ("RBI hikes repo rate to {n}% to fight inflation", "rbi_policy", [("rbi_rates", "up")], ["NIFTY", "BANKNIFTY"], "down", "high", True),
    ("Brent crude jumps {n}% as supply fears grow", "crude_energy", [("crude", "up")], ["NIFTY"], "down", "medium", False),
    ("Oil prices slump {n}% on demand worries", "crude_energy", [("crude", "down")], ["NIFTY"], "up", "medium", False),
    ("Reliance Industries Q2 profit beats estimates, up {n}%", "results", [("company", "up")], ["RELIANCE"], "up", "high", True),
    ("Infosys misses revenue estimates, shares fall {n}%", "results", [("company", "down")], ["INFY"], "down", "high", True),
    ("Rupee hits record low of {n} against the dollar", "currency", [("rupee", "down")], ["NIFTY"], "down", "medium", False),
    ("Fed holds rates steady, Powell signals {n} cuts", "fed_us_rates", [("fed", "down")], ["NIFTY"], "up", "high", True),
    ("Bollywood star's new film earns {n} crore on opening weekend", "other", [], [], "unclear", "low", False),
    ("Sensex falls {n} points in a broad sell-off", "market_report", [], ["NIFTY"], "down", "low", False),
]


def corpus(n=3000, seed=0):
    rng = random.Random(seed)
    stories, labels = [], []
    for i in range(n):
        tpl, ev, ch, tg, view, imp, sch = KINDS[i % len(KINDS)]
        title = tpl.format(n=rng.randint(2, 90)) + rng.choice(["", " - report", " amid volatility", " says analyst"])
        sid = f"s{i:05d}"
        stories.append({"id": sid, "ts": pd.Timestamp("2021-01-01", tz="UTC") + pd.Timedelta(hours=i), "ts_quality": "day", "source": "gnews",
                        "kind": "headline", "symbol": tg[0] if tg else "NIFTY", "title": title, "summary": "", "publisher": "x", "query": "", "link": ""})
        labels.append({"id": sid, "relevant": ev != "other", "event_type": ev, "market_report": ev == "market_report", "scheduled": sch,
                       "surprise": "none", "novelty": "new", "importance": imp,
                       "targets": [{"symbol": s, "role": "primary" if k == 0 else "secondary", "view": view} for k, s in enumerate(tg)],
                       "channels": [{"channel": c, "direction": d} for c, d in ch]})
    return pd.DataFrame(stories), pd.DataFrame(labels).set_index("id")


def test_the_student_learns_the_teachers_labels_on_stories_it_never_saw():
    st, lab = corpus()
    m = SM.Student().fit(st.iloc[:2400], lab)
    new = st.iloc[2400:]
    agr = SM.agreement(pd.DataFrame(m.predict(new)).set_index("id"), lab)
    assert agr["n"] == 600
    assert agr["event_type"] > 0.95 and agr["relevant"] > 0.95 and agr["importance"] > 0.95
    assert agr["channels_f1"] > 0.9 and agr["targets_f1"] > 0.9 and agr["view"] > 0.85


def test_the_students_labels_have_the_teachers_shape():
    st, lab = corpus(1200)
    out = SM.Student().fit(st, lab).predict(st.head(50))
    for o in out:
        assert o["by"] == "student" and isinstance(o["relevant"], bool) and o["event_type"] in NL.EVENT_TYPES
        assert o["importance"] in ("low", "medium", "high", "critical") and o["novelty"] in ("new", "update", "rehash")
        assert all(c["channel"] in NL.CHANNELS and c["direction"] in ("up", "down") for c in o["channels"])
        assert len({c["channel"] for c in o["channels"]}) == len(o["channels"])                 # one direction per channel
        assert all(t["symbol"] in NL.SYMBOLS and t["view"] in ("up", "down", "unclear") for t in o["targets"])


def test_save_and_load_give_the_same_labels(tmp_path):
    st, lab = corpus(1200)
    m = SM.Student().fit(st, lab)
    m.save(tmp_path / "student.joblib")
    assert SM.Student.load(tmp_path / "student.joblib").predict(st.head(30)) == m.predict(st.head(30))


def test_the_gate_ships_only_when_the_student_is_close_to_haiku_against_opus():
    h = {"n": 1500, "relevant": 0.92, "event_type": 0.70, "importance": 0.60, "channels_f1": 0.55, "targets_f1": 0.65}
    close = {**h, "event_type": 0.67, "channels_f1": 0.52}
    far = {**h, "event_type": 0.55}
    assert SM.grade(close, h)["ship"] is True
    g = SM.grade(far, h)
    assert g["ship"] is False and [r["field"] for r in g["fields"] if not r["pass"]] == ["event_type"]


def test_train_and_grade_keeps_the_audit_out_of_the_graded_fit_and_reports_both_agreements():
    st, lab = corpus(2000)
    opus = lab.sample(150, random_state=2)
    m, rep = SM.train_and_grade(st, lab, opus)
    assert rep["train"] < rep["stories"] and rep["holdout"] == 300
    assert rep["haiku_vs_opus"]["event_type"] == 1.0 and rep["student_vs_opus"]["event_type"] > 0.9
    assert rep["gate"]["ship"] is True and m.predict(st.head(1))[0]["by"] == "student"
    assert rep["chosen"] in rep["candidates"] and "holdout_score" in rep["candidates"][rep["chosen"]]     # the student is chosen, not assumed
    assert {"words", "words+chars", "words+chars+meaning"} == set(rep["candidates"])
    conf = rep["confident"]
    assert conf["0.5"]["share"] >= conf["0.85"]["share"] and conf["0.85"]["event_type"] >= conf["0.5"]["event_type"] - 1e-9


def test_the_cli_trains_grades_and_then_labels_only_new_stories(tmp_path):
    import json
    from marketlens.__main__ import main
    st, lab = corpus(2000)
    (tmp_path / "c").mkdir()
    old, new = st.iloc[:1700], st.iloc[1700:]
    old.to_parquet(tmp_path / "c" / "news_gnews_2021.parquet")
    out = tmp_path / "l"
    out.mkdir()
    with (out / "labels_haiku.jsonl").open("w") as f:
        for i, r in lab.loc[old["id"]].iterrows():
            f.write(json.dumps({"id": i, **r.to_dict()}) + "\n")
    with (out / "labels_opus.jsonl").open("w") as f:
        for i, r in lab.loc[old["id"]].sample(120, random_state=1).iterrows():
            f.write(json.dumps({"id": i, **r.to_dict()}) + "\n")
    assert main(["news-student", "--corpus", str(tmp_path / "c"), "--out", str(out), "--mode", "train"]) == 0
    assert json.loads((out / "student_report.json").read_text())["gate"]["ship"] is True
    pd.concat([old, new]).to_parquet(tmp_path / "c" / "news_gnews_2021.parquet")          # a day's new stories arrive
    assert main(["news-student", "--corpus", str(tmp_path / "c"), "--out", str(out), "--mode", "label"]) == 0
    got = [json.loads(x) for x in (out / "labels_student.jsonl").read_text().splitlines()]
    want = set(NL.select(pd.concat([old, new]))["id"]) - set(old["id"])                     # the new stories, duplicates dropped as for the teacher
    assert {g["id"] for g in got} == want and len(want) > 100                               # only the stories the teacher never saw
    assert main(["news-student", "--corpus", str(tmp_path / "c"), "--out", str(out), "--mode", "label"]) == 0
    assert len((out / "labels_student.jsonl").read_text().splitlines()) == len(want)        # nothing labelled twice
