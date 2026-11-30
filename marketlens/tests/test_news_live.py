"""The live labeller (news/live.py): the digest run's headlines become stories; each event gets a card with its
instruments' records (the instrument's own, else all stocks pooled; macro news is NIFTY's), the closest past
headlines (one per headline, however many outlets carried it), nothing for a market wrap or a stale story; and the
cards are sent only over https, never following a redirect, with the key never in an error."""
import json

import pandas as pd
import pytest

from marketlens.news import live as NV

NOW = pd.Timestamp("2026-11-30T05:00:00Z")


def digest(tmp_path, titles):
    items = [{"id": f"{k:012x}", "ts": (NOW - pd.Timedelta(minutes=5 * k)).strftime("%Y-%m-%dT%H:%M:%SZ"), "title": t,
              "link": "https://example.com/a", "source": "Outlet"} for k, t in enumerate(titles)]
    p = tmp_path / "archive.json"
    p.write_text(json.dumps({"v": 1, "asof": NOW.isoformat(), "items": items}))
    return p


INTEL = {"big_z": 1.5, "chance": 0.1336,
         "groups": {"results|INFY": {"n": 40, "big": 0.5, "move_med": 2.1, "move_p80": 4.0, "beat_priced": 0.55, "d_iv": -0.03},
                    "results|STOCKS": {"n": 900, "big": 0.33, "move_med": 1.7},
                    "rbi_policy|NIFTY": {"n": 400, "big": 0.15, "move_med": 0.8}},
         "pool": [{"d": "2025-07-17", "t": "Infosys Q1 results beat estimates", "k": "results", "s": "INFY", "mv": 3.1, "z": 2.0},
                  {"d": "2025-07-17", "t": "Infosys Q1 results beat estimates", "k": "results", "s": "INFY", "mv": 3.1, "z": 2.0},
                  {"d": "2024-10-17", "t": "Infosys Q2 results miss", "k": "results", "s": "INFY", "mv": -2.0, "z": -1.4}],
         "model": {"use": False, "test": {"n": 100, "auc": 0.56, "skill": 0.007, "from": "2025-01-01", "bands": []}}}


def lab(i, kind, targets, imp="high", rel=True, mr=False):
    return {"id": f"{i:012x}", "relevant": rel, "market_report": mr, "event_type": kind, "importance": imp, "scheduled": kind == "results",
            "surprise": "positive", "conf": 0.9, "sure": True, "targets": [{"symbol": s, "role": "primary", "view": "up"} for s in targets]}


def test_the_digest_becomes_stories_and_events_get_cards_with_their_records(tmp_path):
    pytest.importorskip("sklearn")                                 # the similar-headline search
    st = NV.stories_from_digest(digest(tmp_path, ["Infosys Q2 results beat estimates", "TCS results today", "RBI holds repo rate",
                                                  "Sensex ends 300 points higher", "Old Infosys story"]))
    assert list(st["symbol"][:2]) == ["INFY", "TCS"] and st["symbol"].iloc[2] == "NIFTY" and (st["ts_quality"] == "exact").all()
    labels = [lab(0, "results", ["INFY"]), lab(1, "results", ["TCS"]), lab(2, "rbi_policy", []), lab(3, "market_report", ["NIFTY"], mr=True)]
    out = NV.cards(labels, st, INTEL, {"INFY": "stock", "TCS": "stock", "NIFTY": "index"}, now=NOW.to_pydatetime())
    by = {c["title"]: c for c in out["cards"]}
    assert set(by) == {"Infosys Q2 results beat estimates", "TCS results today", "RBI holds repo rate"}      # the market wrap: no card
    infy = by["Infosys Q2 results beat estimates"]["on"][0]
    assert infy["scope"] == "this instrument" and infy["big"] == 0.5 and infy["d_iv"] == -0.03
    assert by["TCS results today"]["on"][0]["scope"] == "all stocks pooled" and by["RBI holds repo rate"]["on"][0]["symbol"] == "NIFTY"
    like = by["Infosys Q2 results beat estimates"]["like"]
    assert sorted(x["t"] for x in like) == ["Infosys Q1 results beat estimates", "Infosys Q2 results miss"]   # one per headline
    assert out["model"] == {"used": False, "test": {"n": 100, "auc": 0.56, "skill": 0.007, "from": "2025-01-01"}}


def test_a_stale_story_has_no_card(tmp_path):
    st = NV.stories_from_digest(digest(tmp_path, ["Infosys Q2 results beat estimates"]))
    late = NOW + pd.Timedelta(hours=NV.HOURS + 1)
    assert NV.cards([lab(0, "results", ["INFY"])], st, INTEL, {"INFY": "stock"}, now=late.to_pydatetime())["cards"] == []


def test_the_cards_are_sent_only_over_https_and_the_key_never_leaks():
    with pytest.raises(ValueError):
        NV.push({"v": 1}, "http://relay.example", "k")
    with pytest.raises(ValueError):
        NV.push({"v": 1}, "https://relay.example", "")
    def refuse(req, timeout=None):
        import urllib.error
        raise urllib.error.HTTPError(req.full_url, 401, "no", {}, None)
    with pytest.raises(RuntimeError) as e:
        NV.push({"v": 1, "cards": []}, "https://relay.example", "sk-secret-77", opener=refuse)
    assert "sk-secret" not in str(e.value) and "401" in str(e.value)
    seen = {}
    class Ok:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return b'{"ok": true, "n": 0}'
    def ok(req, timeout=None):
        seen.update(url=req.full_url, auth=req.headers.get("Authorization"))
        return Ok()
    assert NV.push({"v": 1, "cards": []}, "https://relay.example/live", "tok", opener=ok)["ok"]
    assert seen == {"url": "https://relay.example/news/intel/ingest", "auth": "Bearer tok"}


def test_the_send_step_only_sends_a_cards_file_built_before(tmp_path, monkeypatch):
    from marketlens.__main__ import main
    monkeypatch.delenv("LIVE_URL", raising=False)
    assert main(["news-live", "--out", str(tmp_path), "--send"]) == 1                     # no key, no file: nothing sent


def test_the_record_follows_the_read_and_falls_back_when_it_has_too_few_cases():
    g = {"results|INFY|up": {"n": 30, "day": {"big_up": 0.3}}, "results|STOCKS|down": {"n": 250}, "results|INFY": {"n": 40}, "results|STOCKS": {"n": 900}}
    intel, kinds = {"groups": g}, {"INFY": "stock", "TCS": "stock"}
    assert NV._record(intel, "results", "INFY", kinds, "up") == (g["results|INFY|up"], "this instrument, read the same way")
    assert NV._record(intel, "results", "INFY", kinds, "down") == (g["results|STOCKS|down"], "all stocks, read the same way")
    assert NV._record(intel, "results", "INFY", kinds, "unclear") == (g["results|INFY"], "this instrument")
    assert NV._record(intel, "results", "TCS", kinds, "unclear") == (g["results|STOCKS"], "all stocks pooled")


class NseStub:
    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    def api(self, path):
        self.calls.append(path)
        if self.fail:
            raise RuntimeError("blocked")
        rows = [{"symbol": "INFY", "desc": "Outcome of Board Meeting", "sort_date": "2026-11-30 16:42:10", "seq_id": "1",
                 "attchmntText": "Infosys approves Q2 results: profit up 12%", "attchmntFile": "https://nsearchives.nseindia.com/a.pdf"},
                {"symbol": "ZOMATO", "desc": "Press Release", "sort_date": "2026-11-30 11:00:00", "seq_id": "2", "attchmntText": "x"},
                {"symbol": "TCS", "desc": "Loss of share certificate", "sort_date": "2026-11-30 12:00:00", "seq_id": "3", "attchmntText": "y"}]
        return rows, b"", path


def test_live_nse_filings_for_the_universe_join_the_headlines_with_exact_times():
    f = NV.stories_from_nse(NseStub(), NOW.to_pydatetime() + pd.Timedelta(hours=12).to_pytimedelta(), {"INFY", "TCS"}, say=lambda *a: None)
    assert list(f["title"]) == ["INFY: Outcome of Board Meeting"]              # another company's and a routine filing left out
    assert f["ts_quality"].iloc[0] == "exact" and f["kind"].iloc[0] == "filing" and "profit up 12%" in f["summary"].iloc[0]
    assert len(NV.stories_from_nse(NseStub(fail=True), NOW.to_pydatetime(), {"INFY"}, say=lambda *a: None)) == 0   # NSE down: no filings, no error


def test_one_story_from_several_outlets_is_one_card_kept_at_its_first_report():
    """Five outlets on one RBI decision are one card (the earliest, with the count); a different story of the same
    kind, or the same words a day later, stays its own."""
    def card(i, ts, title, kind="rbi_policy", sym="NIFTY"):
        return {"id": f"c{i}", "ts": ts, "title": title, "label": {"kind": kind}, "on": [{"symbol": sym}]}
    cs = [card(1, "2026-12-05T04:40:00Z", "RBI keeps repo rate unchanged at 5.5%, maintains neutral stance"),
          card(2, "2026-12-05T04:31:00Z", "RBI MPC keeps repo rate unchanged at 5.5% with neutral stance"),
          card(3, "2026-12-05T05:10:00Z", "Repo rate unchanged at 5.5%: RBI keeps neutral stance, cuts GDP forecast"),
          card(4, "2026-12-05T06:00:00Z", "RBI announces new rules for bank lending to NBFCs"),
          card(5, "2026-12-06T09:00:00Z", "RBI keeps repo rate unchanged at 5.5%, maintains neutral stance"),
          card(6, "2026-12-05T04:45:00Z", "RBI keeps repo rate unchanged at 5.5%, maintains neutral stance", sym="BANKNIFTY")]
    out = {c["id"]: c for c in NV.merge_same_story(cs)}
    assert set(out) == {"c2", "c4", "c5", "c6"} and out["c2"]["outlets"] == 3
    assert out["c4"]["outlets"] == 1 and out["c5"]["outlets"] == 1 and "_w" not in out["c2"]


def test_the_live_payload_carries_the_deep_students_own_audit_and_nothing_when_absent(tmp_path):
    import json
    from marketlens.__main__ import _deep_audit
    assert _deep_audit(tmp_path) is None
    (tmp_path / "deep_report.json").write_text(json.dumps({"chosen": "e5-small"}))
    (tmp_path / "deep_e5-small_report.json").write_text(json.dumps({"coverage_95": {"share": 0.38, "event_type": 0.96, "n": 300},
                                                                     "calibration_check": [{"band": "0.9-1.0", "n": 120, "stated": 0.95, "actual": 0.94, "x": 1}]}))
    a = _deep_audit(tmp_path)
    assert a["very_sure_share"] == 0.38 and a["very_sure_agree"] == 0.96 and a["against"] == "Claude Opus"
    assert a["bands"] == [{"band": "0.9-1.0", "n": 120, "stated": 0.95, "actual": 0.94}]
    (tmp_path / "deep_e5-small_report.json").write_text(json.dumps({"calibration_check": [{"band": "0.0-0.4", "n": 100, "stated": 0.3, "actual": 0.4},
                                                                                          {"band": "0.9-1.0", "n": 300, "stated": 0.96, "actual": 0.958}]}))
    b = _deep_audit(tmp_path)                                         # an older report: the most confident band stands in
    assert b["very_sure_agree"] is None and b["top_agree"] == 0.958 and b["top_share"] == 0.75
