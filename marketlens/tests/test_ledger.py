import json
import math

import pytest

from marketlens import ledger as LG

SNAP = {"asof": "2026-12-04 09:11 IST", "prev_close": 25648.5, "prev_date": "2026-12-03", "stale_close": False,
        "cue_gap": {"gap": -0.00095, "open": 25624.15, "sign_out": 0.665}, "regime": {"kind": "stressed"},
        "range": {"exp_move": 0.009, "typical_pts": 260.5, "big_pts": 437.4, "small_pts": 160.3, "over_1_5": 0.266},
        "direction": {"any_works": False, "base_up": 0.464},
        "events": [{"impact": "High"}, {"impact": "High"}, {"impact": "Low"}]}


def base(date, close, ivf=0.15):
    return {"NIFTY": {"asof": date, "close": close, "kind": "index", "iv_front": [0.2, ivf], "iv30": [0.14], "rv21": 0.18,
                      "vrp": [-0.04], "gamma": {"net_total": 2945.2, "flip": 26420.5, "margin": 0.58}},
            "SBIN": {"asof": date, "close": 950.0, "iv_front": [float("nan")], "gamma": {}},
            "BROKEN": {"asof": date}}


@pytest.fixture(autouse=True)
def _no_shipped_backfill(request, tmp_path, monkeypatch):
    if request.node.name != "test_shipped_backfill_rows_are_marked":
        monkeypatch.setattr(LG, "BACKFILL", tmp_path / "none.jsonl")


def test_pre_row_keeps_the_call():
    r = LG.pre_row(SNAP)
    assert r["date"] == "2026-12-04" and r["kind"] == "pre" and r["regime"] == "stressed"
    assert r["gap"] == -0.00095 and r["typical_pts"] == 260.5 and r["events_high"] == 2 and r["direction_works"] is False
    assert LG.pre_row({"asof": ""}) is None


def test_close_row_takes_the_last_finite_reading():
    r = LG.close_row(base("2026-12-03", 25648.5))
    n = r["syms"]["NIFTY"]
    assert r["date"] == "2026-12-03" and "BROKEN" not in r["syms"]
    assert n["iv_front"] == 0.15 and n["iv30"] == 0.14 and n["gamma_margin"] == 0.58
    assert math.isclose(n["move_1d"], 0.15 / math.sqrt(LG.BYEAR), abs_tol=1e-6)
    assert r["syms"]["SBIN"]["iv_front"] is None and r["syms"]["SBIN"]["move_1d"] is None


def test_merge_replaces_the_same_day_and_kind(tmp_path):
    LG.record(tmp_path, {"date": "2026-12-04", "kind": "pre", "asof": "08:50"})
    LG.record(tmp_path, {"date": "2026-12-03", "kind": "close", "syms": {}})
    name = LG.record(tmp_path, {"date": "2026-12-04", "kind": "pre", "asof": "09:11"})
    rows = LG.read(tmp_path / name)
    assert name == "ledger_2026-12.jsonl" and [(r["date"], r["kind"]) for r in rows] == [("2026-12-03", "close"), ("2026-12-04", "pre")]
    assert rows[1]["asof"] == "09:11"


def test_score_range_and_buyer():
    rows = [LG.close_row(base("2026-12-03", 25648.5)), LG.pre_row(SNAP), LG.close_row(base("2026-12-04", 26000.0))]
    s = LG.score(rows)
    d = s["rows"][0]
    mv = 26000.0 / 25648.5 - 1
    assert s["days"] == 1 and d["date"] == "2026-12-04" and math.isclose(d["move"], mv, abs_tol=1e-6)
    assert d["inside_typical"] is False and d["beyond_big"] is False and d["over_1_5"] is True
    assert math.isclose(d["buyer"], (mv / (0.15 / math.sqrt(LG.BYEAR))) ** 2 - 1, abs_tol=2e-3)
    assert s["up_share"] == 1.0 and s["scored_mornings"] == 1 and s["over_1_5_expected"] == 0.266
    assert LG.score(rows, "SBIN")["days"] == 1 and "buyer" not in LG.score(rows, "SBIN")["rows"][0]


def test_run_locally_without_a_release(tmp_path):
    site = tmp_path / "site"
    (site / "data").mkdir(parents=True)
    assert LG.run(site, "pre", release=None) is None                       # no brief, nothing written
    (site / "data" / "premarket.json").write_text(json.dumps(SNAP))
    (site / "data" / "live_base.json").write_text(json.dumps(base("2026-12-04", 26000.0)))
    assert LG.run(site, "pre", release=None, work=tmp_path / "w") == "ledger_2026-12.jsonl"
    LG.run(site, "close", release=None, work=tmp_path / "w")
    assert [r["kind"] for r in LG.read(tmp_path / "w" / "ledger_2026-12.jsonl")] == ["close", "pre"]


def test_run_pulls_then_pushes_the_month(tmp_path, monkeypatch):
    calls = []

    class Store:
        def __init__(self, tag, **kw):
            calls.append(("init", tag, kw["title"]))

        def pull(self, dest, names):
            calls.append(("pull", names))
            (dest / names[0]).write_text(json.dumps({"date": "2026-12-01", "kind": "close", "syms": {}}) + "\n")
            return names

        def push(self, src, names):
            calls.append(("push", names, len(LG.read(src / names[0]))))

    import quantdesk.data.warehouse as W
    monkeypatch.setattr(W, "ReleaseStore", Store)
    site = tmp_path / "site"
    (site / "data").mkdir(parents=True)
    (site / "data" / "premarket.json").write_text(json.dumps(SNAP))
    LG.run(site, "pre")
    assert calls == [("init", "lens-ledger", LG.TITLE), ("pull", ["ledger_2026-12.jsonl"]), ("push", ["ledger_2026-12.jsonl"], 2)]


def test_backfill_fills_only_missing_days(tmp_path):
    bf = tmp_path / "bf.jsonl"
    LG.write(bf, [{"date": "2026-12-03", "kind": "close", "syms": {"NIFTY": {"close": 1.0}}, "backfilled": {"why": "before the ledger"}},
                  {"date": "2026-12-04", "kind": "close", "syms": {"NIFTY": {"close": 9.0}}, "backfilled": {"why": "x"}},
                  {"date": "2026-11-28", "kind": "close", "syms": {}, "backfilled": {"why": "other month"}},
                  {"date": "2026-12-02", "kind": "close", "syms": {}}])                     # not marked: ignored
    out = tmp_path / "led"
    out.mkdir()
    name = LG.record(out, {"date": "2026-12-04", "kind": "close", "syms": {"NIFTY": {"close": 2.0}}}, backfill=bf)
    rows = LG.read(out / name)
    assert [(r["date"], r["kind"]) for r in rows] == [("2026-12-03", "close"), ("2026-12-04", "close")]
    assert rows[1]["syms"]["NIFTY"]["close"] == 2.0 and "backfilled" in rows[0]         # the written row wins


def test_shipped_backfill_rows_are_marked():
    rows = LG.read(LG.BACKFILL)
    assert rows and all(r.get("backfilled", {}).get("why") for r in rows)
