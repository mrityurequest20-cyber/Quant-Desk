"""The free teachers (news/teachers.py): probe finds the model and prints no key; labels are checked against the schema
and resumable; a rate limit backs off without losing stories; and the vote weights each teacher by its grade against Opus."""
import json
from types import SimpleNamespace as NS

import pandas as pd

from marketlens.news import label as NL, teachers as T


class Resp:
    def __init__(self, status, body=None, text=""):
        self.status_code, self._b, self.text = status, body, text
        self.ok = 200 <= status < 300

    def json(self):
        return self._b

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, models, answer, limited=0):
        self.models, self.answer, self.limited, self.posts = models, answer, limited, []

    def get(self, url, headers=None, timeout=None):
        return Resp(200, {"data": [{"id": m} for m in self.models]})

    def post(self, url, headers=None, json=None, timeout=None):
        self.posts.append(json)
        if json.get("max_tokens") == 5:
            return Resp(200, {"choices": [{"message": {"content": "OK"}}]})
        if self.limited:
            self.limited -= 1
            return Resp(429)
        items = __import__("json").loads(json["messages"][1]["content"].split("\n", 1)[1])
        return Resp(200, {"choices": [{"message": {"content": "```json\n" + __import__("json").dumps({"labels": [self.answer(it) for it in items]}) + "\n```"}}]})


def good(it):
    return {"i": it["i"], "relevant": True, "event_type": "results", "market_report": False, "scheduled": True, "surprise": "positive",
            "novelty": "new", "importance": "high", "targets": [{"symbol": "INFY", "role": "primary", "view": "up"}, {"symbol": "XYZ", "role": "primary", "view": "up"}],
            "channels": [{"channel": "company", "direction": "up"}, {"channel": "made_up", "direction": "up"}]}


def stories(n):
    return pd.DataFrame([{"id": f"s{k}", "ts": pd.Timestamp("2024-01-02", tz="UTC"), "ts_quality": "day", "source": "gnews", "kind": "headline",
                          "symbol": "INFY", "title": f"Infosys beats estimates {k}", "summary": "", "publisher": "x", "query": "", "link": ""} for k in range(n)])


def test_probe_picks_the_first_offered_model_and_never_shows_the_key(monkeypatch):
    monkeypatch.setenv("GROQ_KEY", "sk-secret-123")
    for k in ("NVIDIA_KEY", "GEMINI_KEY", "OLLAMA_KEY"):
        monkeypatch.delenv(k, raising=False)
    out = T.probe(FakeSession(["qwen/qwen3-32b", "llama-3.3-70b-versatile"], good))
    assert out["groq"]["ok"] and out["groq"]["model"] == "llama-3.3-70b-versatile" and out["groq"]["models_listed"] == 2
    assert out["nvidia"]["ok"] is False and "sk-secret" not in json.dumps(out)


def test_labels_are_schema_checked_resumable_and_survive_a_rate_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_KEY", "k")
    st = stories(25)
    s = FakeSession([], good, limited=2)
    r = T.label_with("groq", "m", st, tmp_path, budget_s=1e9, session=s, say=lambda *a: None, sleep=lambda x: None)
    labs = [json.loads(x) for x in (tmp_path / "labels_groq.jsonl").read_text().splitlines()]
    assert r["new"] == 25 and len(labs) == 25
    assert labs[0]["targets"] == [{"symbol": "INFY", "role": "primary", "view": "up"}]          # the made-up symbol dropped
    assert labs[0]["channels"] == [{"channel": "company", "direction": "up"}]                   # and the made-up channel
    again = T.label_with("groq", "m", st, tmp_path, budget_s=1e9, session=FakeSession([], good), say=lambda *a: None, sleep=lambda x: None)
    assert again["new"] == 0 and again["total"] == 25                                            # nothing labelled twice


def test_a_label_with_a_value_outside_the_schema_is_dropped():
    assert T.clean({"id": "a", **{k: v for k, v in good({"i": 0}).items() if k != "i"}}) is not None
    bad = {"id": "a", **{k: v for k, v in good({"i": 0}).items() if k != "i"}, "event_type": "earnings!"}
    assert T.clean(bad) is None


def test_the_vote_follows_the_teachers_that_agree_with_opus():
    def lab(et, imp="high", tg=("INFY",)):
        return {"relevant": True, "market_report": False, "scheduled": False, "surprise": "none", "novelty": "new", "importance": imp,
                "event_type": et, "targets": [{"symbol": s, "role": "primary", "view": "up"} for s in tg], "channels": []}
    ids = [f"s{k}" for k in range(300)]
    opus = pd.DataFrame([{"id": i, **lab("results")} for i in ids]).set_index("id")
    good_t = pd.DataFrame([{"id": i, **lab("results")} for i in ids]).set_index("id")
    poor_t = pd.DataFrame([{"id": i, **lab("other", tg=("TCS",))} for i in ids]).set_index("id")
    w = T.weights({"haiku": good_t, "groq": good_t.copy(), "nvidia": poor_t}, opus)
    assert w["haiku"]["event_type"] == 1.0 and w["nvidia"]["event_type"] == 0.0
    new = pd.DataFrame([{"id": "n1", **lab("results")}]).set_index("id")
    v = T.vote({"haiku": new, "groq": new.copy(), "nvidia": pd.DataFrame([{"id": "n1", **lab("other", tg=("TCS",))}]).set_index("id")}, w)
    assert v.loc["n1", "event_type"] == "results" and [t["symbol"] for t in v.loc["n1", "targets"]] == ["INFY"] and v.loc["n1", "teachers"] == 3


def test_consensus_grades_every_teacher_but_never_votes_with_opus(tmp_path):
    rows = [{"id": f"s{k}", **{k2: v for k2, v in good({"i": 0}).items() if k2 != "i"}} for k in range(250)]
    for name in ("opus", "haiku", "groq"):
        (tmp_path / f"labels_{name}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    voted, rep = T.consensus(tmp_path)
    assert set(rep["teachers"]) == {"haiku", "groq"} and len(voted) == 250 and int(voted["teachers"].max()) == 2


def test_with_a_student_the_teachers_label_its_least_sure_stories_first():
    st = stories(6)
    opus = pd.DataFrame([{"id": "s5", "event_type": "results"}]).set_index("id")
    class Stub:
        def predict(self, df):
            return [{"id": i, "conf": {"s0": 0.9, "s1": 0.2, "s2": 0.6, "s3": 0.4, "s4": 0.95}[i]} for i in df["id"]]
    assert list(T.order(st, opus, student=Stub())["id"]) == ["s5", "s1", "s3", "s2", "s0", "s4"]       # audit first, then least sure
    assert list(T.order(st, opus)["id"])[0] == "s5" and len(T.order(st, opus)) == 6


def test_the_probe_ranks_the_models_a_key_offers_and_passes_over_one_that_needs_credits(monkeypatch):
    monkeypatch.setenv("NVIDIA_KEY", "k")
    for k in ("GROQ_KEY", "GEMINI_KEY", "OLLAMA_KEY"):
        monkeypatch.delenv(k, raising=False)
    listed = ["nvidia/nv-embedqa-e5-v5", "meta/llama-guard-4-12b", "mistralai/mistral-small-24b-instruct", "nvidia/llama-3.3-nemotron-super-49b-v1.5",
              "deepseek-ai/deepseek-r1"]
    assert T.candidates_from(listed, ["meta/llama-3.3-70b-instruct"])[:2] == ["nvidia/llama-3.3-nemotron-super-49b-v1.5", "deepseek-ai/deepseek-r1"]
    class Paywall(FakeSession):
        def post(self, url, headers=None, json=None, timeout=None):
            if json.get("model") == "nvidia/llama-3.3-nemotron-super-49b-v1.5":
                return Resp(402, text="add credits")
            return super().post(url, headers, json, timeout)
    out = T.probe(Paywall(listed, good))
    assert out["nvidia"]["ok"] and out["nvidia"]["model"] == "deepseek-ai/deepseek-r1"
    assert [t["status"] for t in out["nvidia"]["tried"]] == [402, 200]


def test_labels_are_saved_as_they_go_not_only_at_the_end(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_KEY", "k")
    t = {"now": 0.0}
    saves = []
    def tick(x):
        t["now"] += 400
    T.label_with("groq", "m", stories(40), tmp_path, budget_s=1e9, session=FakeSession([], good), say=lambda *a: None, sleep=tick,
                 clock=lambda: t["now"], on_save=lambda p: saves.append(sum(1 for _ in p.open())), save_every_s=600)
    assert len(saves) >= 2 and saves[0] < 40 and saves[-1] == 40          # pushed mid-run, and once more at the end


def test_the_probe_reports_only_the_rate_limit_headers():
    h = {"x-ratelimit-remaining-requests": "812", "x-ratelimit-limit-requests": "1000", "Authorization": "Bearer sk-x", "set-cookie": "a"}
    assert T.usage_headers(h) == {"x-ratelimit-remaining-requests": "812", "x-ratelimit-limit-requests": "1000"}
    assert T.usage_headers(None) == {}


def test_a_trial_sends_one_real_request_per_teacher_and_counts_the_labels_that_pass(monkeypatch):
    monkeypatch.setenv("GROQ_KEY", "sk-secret-9")
    class Limited(FakeSession):
        def post(self, url, headers=None, json=None, timeout=None):
            return Resp(429, text="Rate limit reached for model in organization: tokens per minute (TPM): Limit 8000, key sk-secret-9")
    ok = T.trial(stories(12), {"groq": {"model": "m"}}, session=FakeSession([], good))["groq"]
    assert ok["status"] == 200 and ok["labels_ok"] == 10 and ok["of"] == 10
    bad = T.trial(stories(12), {"groq": {"model": "m"}}, session=Limited([], good))["groq"]
    assert bad["status"] == 429 and "TPM" in bad["error"] and "sk-secret" not in bad["error"]


class Script(FakeSession):
    """Answers each labelling request from a script: an int is that HTTP status, "timeout" raises, "junk" is a malformed
    answer, None is a good answer (with a token count)."""
    def __init__(self, script, tokens=4000):
        super().__init__([], good)
        self.script, self.tokens, self.models_used = list(script), tokens, []

    def post(self, url, headers=None, json=None, timeout=None):
        import requests
        self.models_used.append(json["model"])
        step = self.script.pop(0) if self.script else None
        if step == "timeout":
            raise requests.exceptions.ReadTimeout()
        if isinstance(step, int):
            r = Resp(step, text="busy")
            r.headers = {"retry-after": "7"} if step == 429 else {}
            return r
        if step == "junk":
            return Resp(200, {"choices": [{"message": {"content": '{"labels": ["oops", 3]}'}}], "usage": {"total_tokens": 10}})
        r = super().post(url, headers, json, timeout)
        r._b["usage"] = {"total_tokens": self.tokens}
        return r


def run(tmp_path, session, n=20, **kw):
    sleeps = []
    out = T.label_with("groq", "m1", stories(n), tmp_path, budget_s=1e9, session=session, say=lambda *a: None,
                       sleep=sleeps.append, **kw)
    return out, sleeps


def test_an_overloaded_or_slow_provider_is_retried_on_the_same_stories(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_KEY", "k")
    out, _ = run(tmp_path, Script([503, "timeout", None, None]))
    assert out["new"] == 20 and out["failed"] == 2                 # nothing skipped: both failures were retried


def test_a_model_that_keeps_failing_is_swapped_for_the_next_offered(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_KEY", "k")
    s = Script(["timeout"] * 4)
    out, _ = run(tmp_path, s, alternates=["m2"])
    assert out["new"] == 20 and out["model"] == "m2" and s.models_used[:4] == ["m1"] * 4 and set(s.models_used[4:]) == {"m2"}


def test_a_malformed_answer_costs_its_stories_and_never_stops_the_run(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_KEY", "k")
    out, _ = run(tmp_path, Script(["junk", None]))
    assert out["new"] == 10 and out["requests"] == 2


def test_the_pace_follows_the_tokens_per_minute_cap_and_the_providers_retry_after(tmp_path, monkeypatch):
    monkeypatch.setenv("GROQ_KEY", "k")
    out, sleeps = run(tmp_path, Script([None, 429, None], tokens=3750))
    assert out["new"] == 20
    assert 30 in [round(x) for x in sleeps]                       # 3,750 tokens of a 7,500-a-minute cap: half a minute
    assert any(x >= 7 for x in sleeps)                            # the 429 waited at least as long as retry-after said
    assert T._retry_after({"x-ratelimit-reset-tokens": "2m52.8s"}) == 172.8 and T._retry_after({"retry-after": "5"}) == 5.0
    assert T._retry_after({"x-ratelimit-reset-tokens": "585ms"}) == 0.585 and T._retry_after({}) is None


def test_bakeoff_ranks_on_opus_and_needs_coverage(tmp_path, monkeypatch):
    import json as _json
    import pandas as pd
    from marketlens.news import teachers as T
    monkeypatch.setenv("NVIDIA_KEY", "x")
    ids = [f"s{i}" for i in range(20)]
    stories = pd.DataFrame({"id": ids, "title": ["t"] * 20})
    def lab(et):
        return {"relevant": True, "market_report": False, "scheduled": False, "event_type": et, "surprise": "none", "novelty": "new",
                "importance": "medium", "targets": [{"symbol": "TCS", "role": "primary", "view": "unclear"}], "channels": []}
    opus = pd.DataFrame([{"id": i, **lab("results")} for i in ids]).set_index("id")

    def fake(p, m, sample, d, budget, say=print):
        k = {"good": len(sample), "bad": len(sample), "slow": 5}[m]                  # "slow" labels too few to be scored
        et = "results" if m != "bad" else "other"
        with open(d / f"labels_{p}.jsonl", "w") as f:
            for i in list(sample["id"])[:k]:
                f.write(_json.dumps({"id": i, **lab(et)}) + "\n")
    rep = T.bakeoff(stories, opus, tmp_path, cands={"nvidia": ["bad", "good", "slow"]}, n=10, say=lambda *_: None, label=fake)
    rows = {r["model"]: r for r in rep["providers"]["nvidia"]["models"]}
    assert rep["providers"]["nvidia"]["best"] == "good" and rows["good"]["score"] > rows["bad"]["score"]
    assert rows["slow"]["score"] is None and rows["slow"]["labelled"] == 5


def test_fallback_skips_small_and_special_models():
    from marketlens.news import teachers as T
    got = T.candidates_from(["fastino/gliner2-pii", "google/gemma-3-4b-it", "allam-2-7b", "minimaxai/minimax-m3.1-flash",
                             "mistralai/mistral-large-4-1t-a52b", "nvidia/nemotron-3.5-content-safety"], [])
    assert got == ["mistralai/mistral-large-4-1t-a52b", "minimaxai/minimax-m3.1-flash"]
