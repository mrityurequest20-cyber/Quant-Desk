"""The deep student (news/deep.py), offline: a tiny BERT and a WordPiece vocabulary are built on the spot from the test's
own stories (no download), trained for a few seconds, and checked for what matters: it learns the fields, its labels
have the teacher's shape and pass the free teachers' schema check, calibration fits, a save and load gives the same
labels, and the gate ships only a student that beats both bars."""
import json

import numpy as np
import pandas as pd
import pytest

torch = pytest.importorskip("torch")
pytest.importorskip("transformers")

from marketlens.news import aliases as AL, deep as D, teachers as T  # noqa: E402

KINDS = {"results": "{n} quarterly results beat estimates, profit jumps", "order_contract": "{n} wins large order from railways",
         "management_change": "{n} appoints new chief executive officer", "broker_call": "brokerage upgrades {n} to buy, raises target"}
NAMES = {"INFY": "Infosys", "TCS": "TCS", "MARUTI": "Maruti Suzuki", "BHEL": "BHEL"}


def corpus(n=480, seed=0):
    rng = np.random.default_rng(seed)
    st, lab = [], []
    for k in range(n):
        kind = list(KINDS)[k % 4]
        sym = list(NAMES)[(k // 4) % 4]
        up = kind != "management_change"
        st.append({"id": f"s{k}", "ts": pd.Timestamp("2021-01-01", tz="UTC") + pd.Timedelta(days=k), "ts_quality": "day", "source": "gnews",
                   "kind": "headline", "symbol": sym, "title": KINDS[kind].format(n=NAMES[sym]) + f" ({int(rng.integers(100))})",
                   "summary": "", "publisher": "x", "query": "", "link": ""})
        lab.append({"id": f"s{k}", "relevant": True, "market_report": False, "scheduled": kind == "results",
                    "event_type": kind, "surprise": "positive" if kind == "results" else "none", "novelty": "new",
                    "importance": "high" if kind in ("results", "order_contract") else "medium",
                    "targets": [{"symbol": sym, "role": "primary", "view": "up" if up else "unclear"}],
                    "channels": [{"channel": "company", "direction": "up"}] if up else []})
    return pd.DataFrame(st), pd.DataFrame(lab).set_index("id")


@pytest.fixture(scope="module")
def tiny(tmp_path_factory):
    from tokenizers import Tokenizer, models, normalizers, pre_tokenizers, trainers
    from transformers import BertConfig, BertModel, BertTokenizerFast
    folder = tmp_path_factory.mktemp("tiny")
    st, _ = corpus()
    tk = Tokenizer(models.WordPiece(unk_token="[UNK]"))
    tk.normalizer, tk.pre_tokenizer = normalizers.BertNormalizer(lowercase=True), pre_tokenizers.BertPreTokenizer()
    tk.train_from_iterator(D.text_for(st), trainers.WordPieceTrainer(vocab_size=400, special_tokens=["[PAD]", "[UNK]", "[CLS]", "[SEP]", "[MASK]"]))
    BertTokenizerFast(tokenizer_object=tk, unk_token="[UNK]", pad_token="[PAD]", cls_token="[CLS]", sep_token="[SEP]",
                      mask_token="[MASK]").save_pretrained(folder)
    BertModel(BertConfig(vocab_size=tk.get_vocab_size(), hidden_size=48, num_hidden_layers=2, num_attention_heads=4,
                         intermediate_size=96, max_position_embeddings=128)).save_pretrained(folder)
    return str(folder)


def test_the_encoder_reads_the_story_and_the_names_the_alias_table_finds():
    st, _ = corpus(4)
    t = D.text_for(st)[0]
    assert "Infosys" in t and "searched for INFY" in t and "names: INFY" in t
    assert AL.hits("Kotak Mahindra Bank shares fall") == ["KOTAKBANK"] and AL.hits("Mahindra & Mahindra SUV sales") == ["M&M"]
    assert AL.hits("Reliance Power wins bid") == [] and AL.hits("Reliance Industries Q2") == ["RELIANCE"]
    assert AL.hits("Bank Nifty slips 1%") == ["BANKNIFTY"] and AL.hits("Nifty IT index gains") == []


def test_it_learns_every_field_and_labels_in_the_teachers_shape(tiny, tmp_path):
    st, lab = corpus()
    train, test = st.iloc[:400], st.iloc[400:]
    m = D.DeepStudent(base=tiny, max_len=48).fit(train, lab, budget_s=600, epochs=8, batch=16, lr=3e-3, head_lr=5e-3, say=lambda *a: None)
    fitted = m.calibrate(train.iloc[-80:], lab)
    assert set(fitted["temperature"]) >= {"event_type", "importance"} and 0 < fitted["thresholds"]["targets"] < 1
    pred = pd.DataFrame(m.predict(test)).set_index("id")
    from marketlens.news import student as SM
    agr = SM.agreement(pred, lab)
    assert agr["event_type"] > 0.9 and agr["targets_f1"] > 0.9 and agr["importance"] > 0.9
    one = m.predict(test.iloc[:1])[0]
    assert one["by"] == "student" and 0 < one["conf"] <= 1 and T.clean({k: v for k, v in one.items() if k not in ("by", "conf")}) is not None
    m.save(tmp_path / "m")
    again = D.DeepStudent.load(tmp_path / "m").predict(test.iloc[:10])
    assert [a["event_type"] for a in again] == list(pred["event_type"].iloc[:10]) and json.loads((tmp_path / "m" / "meta.json").read_text())["symbols"]


def test_the_grade_holds_out_the_audit_and_the_gate_needs_both_bars(tiny):
    st, lab = corpus()
    opus = lab.iloc[-40:].copy()
    m, rep = D.train_and_grade(st, lab, opus, base=tiny, budget_s=300, say=lambda *a: None, epochs=2)
    assert rep["train"] + rep["calibration"] + rep["test"] + len(opus) <= len(st) and "deep_vs_opus" in rep
    good = {"deep_vs_opus": {k: 0.9 for k in ("relevant", "event_type", "importance", "channels_f1", "targets_f1")},
            "haiku_vs_opus": {k: 0.88 for k in ("relevant", "event_type", "importance", "channels_f1", "targets_f1")}}
    assert D.gate(good)["ship"]
    assert not D.gate(good | {"linear_vs_opus": {k: 0.95 for k in good["deep_vs_opus"]}})["ship"]     # must beat the linear student
    assert not D.gate(good | {"haiku_vs_opus": {k: 0.99 for k in good["deep_vs_opus"]}})["ship"]     # and stay within Haiku's bar


def test_select_picks_the_best_held_out_candidate_and_ships_it_only_through_the_gate(tmp_path):
    from marketlens.__main__ import main
    key = ("relevant", "event_type", "importance", "channels_f1", "targets_f1")
    for name, test, ship in (("bge-small", 0.80, True), ("minilm-l6", 0.75, True), ("e5-small", 0.82, False)):
        (tmp_path / f"deep_{name}_report.json").write_text(json.dumps({"base": name, "test_vs_teacher": {k: test for k in key},
                                                                       "gate": {"ship": ship, "deep_key_mean": test}}))
    assert main(["news-deep", "--corpus", str(tmp_path / "c"), "--out", str(tmp_path), "--mode", "select"]) == 0
    rep = json.loads((tmp_path / "deep_report.json").read_text())
    assert rep["chosen"] == "bge-small" and rep["ship"] is True and "passed the gate" in rep["why"]   # e5 was best but failed
    assert set(rep["candidates"]) == {"bge-small", "minilm-l6", "e5-small"}
    for f in tmp_path.glob("deep_*_report.json"):
        f.write_text(json.dumps(json.loads(f.read_text()) | {"gate": {"ship": False}}))
    assert main(["news-deep", "--corpus", str(tmp_path / "c"), "--out", str(tmp_path), "--mode", "select"]) == 0
    kept = json.loads((tmp_path / "deep_report.json").read_text())
    assert kept["ship"] is True and kept["last_challenge"]["result"] == "the champion stays"   # a failed retrain keeps the champion
    (tmp_path / "deep_report.json").unlink()                     # with no champion yet, nothing that failed the gate ships
    assert main(["news-deep", "--corpus", str(tmp_path / "c"), "--out", str(tmp_path), "--mode", "select"]) == 0
    assert json.loads((tmp_path / "deep_report.json").read_text())["ship"] is False
    from marketlens.__main__ import _deep_if_shipped
    assert _deep_if_shipped(tmp_path) is None                    # none passed the gate: the linear student keeps labelling


def test_select_replaces_a_linear_baseline_that_had_seen_the_audit_with_its_clean_grade(tmp_path):
    from marketlens.__main__ import main
    key = ("relevant", "event_type", "importance", "channels_f1", "targets_f1")
    deep, haiku = {k: 0.80 for k in key}, {k: 0.80 for k in key}
    leaky, clean = {k: 0.85 for k in key}, {k: 0.76 for k in key}          # the deployed linear saw the audit stories
    old = {"base": "m", "test_vs_teacher": deep, "deep_vs_opus": deep, "haiku_vs_opus": haiku, "linear_vs_opus": leaky}
    old["gate"] = D.gate(old)
    assert old["gate"]["ship"] is False
    (tmp_path / "deep_minilm-l6_report.json").write_text(json.dumps(old))
    (tmp_path / "student_report.json").write_text(json.dumps({"student_vs_opus": clean}))
    assert main(["news-deep", "--corpus", str(tmp_path / "c"), "--out", str(tmp_path), "--mode", "select"]) == 0
    rep = json.loads((tmp_path / "deep_report.json").read_text())
    assert rep["ship"] is True and rep["gate"]["linear_key_mean"] == 0.76


def test_the_hybrid_takes_a_field_from_the_linear_student_only_where_it_reads_it_clearly_better(tiny, tmp_path):
    from marketlens.news import student as SM
    st, lab = corpus()
    train, cal = st.iloc[:400], st.iloc[400:]
    m = D.DeepStudent(base=tiny, max_len=48).fit(train, lab, budget_s=300, epochs=1, batch=16, lr=1e-4, head_lr=1e-3, say=lambda *a: None)
    m.calibrate(cal, lab)
    lin = SM.Student(chars=True).fit(train, lab)                    # the linear student learns this toy data perfectly
    rep = m.attach_linear(lin, cal, lab)
    assert rep["from_linear"] and all(rep["linear"][k] > rep["deep"][k] for k, f in D.DeepStudent.HYBRID_KEYS.items() if f in rep["from_linear"])
    agr = SM.agreement(pd.DataFrame(m.predict(cal)).set_index("id"), lab)
    assert agr["event_type"] >= rep["linear"]["event_type"] - 1e-9 or "event_type" not in rep["from_linear"]
    m.save(tmp_path / "h")
    again = D.DeepStudent.load(tmp_path / "h")
    assert again.from_linear == m.from_linear and [o["event_type"] for o in again.predict(cal.iloc[:8])] == [o["event_type"] for o in m.predict(cal.iloc[:8])]


def test_a_weekly_challenger_replaces_the_champion_only_by_beating_it(tmp_path):
    from marketlens.__main__ import main
    key = ("relevant", "event_type", "importance", "channels_f1", "targets_f1")
    def report(name, score, trained):
        return {"base": name, "trained": trained, "linear_fair": True, "test_vs_teacher": {k: score for k in key},
                "gate": {"ship": True, "deep_key_mean": score}}
    champion = {"chosen": "e5-small", "base": "e5-small", "trained": {"steps": 1}, "ship": True, "gate": {"ship": True, "deep_key_mean": 0.784}}
    (tmp_path / "deep_report.json").write_text(json.dumps(champion))
    (tmp_path / "deep_e5-small_report.json").write_text(json.dumps(report("e5-small", 0.786, {"steps": 2})))   # +0.2: not enough
    assert main(["news-deep", "--corpus", str(tmp_path / "c"), "--out", str(tmp_path), "--mode", "select"]) == 0
    kept = json.loads((tmp_path / "deep_report.json").read_text())
    assert kept["trained"] == {"steps": 1} and kept["last_challenge"]["result"] == "the champion stays"
    (tmp_path / "deep_e5-small_report.json").write_text(json.dumps(report("e5-small", 0.80, {"steps": 3})))    # +1.6: replaces it
    assert main(["news-deep", "--corpus", str(tmp_path / "c"), "--out", str(tmp_path), "--mode", "select"]) == 0
    won = json.loads((tmp_path / "deep_report.json").read_text())
    assert won["trained"] == {"steps": 3} and won["last_challenge"]["result"] == "the challenger replaces the champion"


def test_the_95_line_counts_the_very_sure_labels_and_their_accuracy():
    pred = pd.DataFrame({"id": ["a", "b", "c", "d"], "event_type": ["results", "results", "other", "results"],
                         "very_sure": [True, True, False, False]}).set_index("id")
    opus = pd.DataFrame({"id": ["a", "b", "c", "d"], "event_type": ["results", "broker_call", "other", "results"]}).set_index("id")
    assert D.coverage(pred, opus) == {"share": 0.5, "event_type": 0.5, "n": 2}
