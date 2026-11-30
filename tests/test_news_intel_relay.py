"""The relay's live news cards (deploy/cloudflare/news.js /news/intel, routed in live.js), run under Node: only the
INGEST key writes and only the READ key reads; every field is checked (a card without a valid label or instrument
is dropped, unknown fields never survive, links must be https, numbers are bounded); the newest set replaces the
last; the digest beside it is untouched."""
from __future__ import annotations

import pytest

from tests.test_news_relay import I, R, needs_node, run

CARD = """
const card = (i, extra = {}) => ({ id: (i + 4096).toString(16).padStart(12, "0"), ts: "2026-11-30T05:" + String(10 + i).padStart(2, "0") + ":00Z",
  title: "Infosys results " + i, link: "https://example.com/" + i, source: "Outlet",
  label: { kind: "results", importance: "high", scheduled: true, surprise: "positive", conf: 0.91, sure: true, very_sure: false },
  on: [{ symbol: "INFY", view: "up", scope: "this instrument", n: 40, big: 0.5, move_med: 2.1, move_p80: 4.0, beat_priced: 0.55, d_iv: -0.03,
         flows: { most: "short build-up", share: 0.4 }, spill: { NIFTY: 0.12 }, day: { big_up: 0.3, big_down: 0.1, small: 0.6, up: 0.6, junk: 9 },
         next5: { n: 30, up: 0.55, med: 0.4, p20: -1.2, p80: 2.0 }, direction: { level: "early", test: "clean", what: "the move", lean: "the way the story reads", hit: 0.65, n: 63, p: 0.02 } }],
  like: [{ d: "2025-07-17", t: "Infosys Q1 beat", s: "INFY", mv: 3.1, z: 2.0 }], ...extra });
const intel = (cards, extra = {}) => ({ v: 1, asof: "2026-11-30T05:30:00Z", student: "deep", big_z: 1.5, chance: 0.1336, model: { used: false, test: { n: 100, auc: 0.56, skill: 0.007 } }, cards, ...extra });
"""


@needs_node
def test_only_the_ingest_key_writes_and_only_the_read_key_reads_the_cards(tmp_path):
    out = run(tmp_path, CARD + """
out.anon = (await call("POST", "/news/intel/ingest", { body: intel([card(1)]) })).status;
out.readKeyWrites = (await call("POST", "/news/intel/ingest", { token: READ, body: intel([card(1)]) })).status;
out.ok = await call("POST", "/news/intel/ingest", { token: ING, body: intel([card(1), card(2)]) });
out.ingestReads = (await call("GET", "/news/intel", { token: ING })).status;
out.read = await call("GET", "/news/intel", { token: READ });
out.digest = await call("GET", "/news", { token: READ });
""")
    assert out["anon"] == 401 and out["readKeyWrites"] == 401 and out["ingestReads"] == 401
    assert out["ok"]["status"] == 200 and out["ok"]["body"]["n"] == 2
    got = out["read"]["body"]["intel"]
    assert [c["title"] for c in got["cards"]] == ["Infosys results 2", "Infosys results 1"] and got["student"] == "deep"
    assert out["digest"]["body"]["digest"] is None                                    # the cards never become the digest


@needs_node
def test_every_field_is_checked_and_anything_else_is_dropped(tmp_path):
    out = run(tmp_path, CARD + """
const bad = [
  card(1, { label: { kind: "Results!", importance: "high" } }),                   // a kind outside the pattern
  card(2, { on: [{ symbol: "<script>", n: 10 }] }),                                 // no valid instrument
  card(3, { link: "javascript:alert(1)", secret: "x", on: [{ ...card(0).on[0], evil: 1, big: 7, direction: { level: "certain", test: "clean", hit: 0.9, n: 9 } }] }),
];
const r = await call("POST", "/news/intel/ingest", { token: ING, body: intel(bad, { extra: "dropped" }) });
out.status = r.status; out.n = r.body.n;
out.held = (await call("GET", "/news/intel", { token: READ })).body.intel;
out.notJson = (await call("POST", "/news/intel/ingest", { token: ING, body: "{" })).status;
out.notIntel = (await call("POST", "/news/intel/ingest", { token: ING, body: { v: 2, cards: [] } })).status;
""")
    assert out["status"] == 200 and out["n"] == 1 and out["notJson"] == 400 and out["notIntel"] == 400
    c = out["held"]["cards"][0]
    assert c["title"] == "Infosys results 3" and c["link"] == "" and "secret" not in c and "extra" not in out["held"]
    assert c["on"][0]["day"] == {"big_up": 0.3, "big_down": 0.1, "small": 0.6, "up": 0.6} and c["on"][0]["next5"]["p20"] == -1.2
    on = c["on"][0]
    assert "evil" not in on and "big" not in on and "direction" not in on            # out of range or unknown: gone


@needs_node
def test_the_newest_cards_replace_the_last(tmp_path):
    out = run(tmp_path, CARD + """
await call("POST", "/news/intel/ingest", { token: ING, body: intel([card(1), card(2)]) });
await call("POST", "/news/intel/ingest", { token: ING, body: intel([card(5)]) });
out.held = (await call("GET", "/news/intel", { token: READ })).body.intel;
""")
    assert [c["title"] for c in out["held"]["cards"]] == ["Infosys results 5"]


def test_the_relay_keeps_the_label_audit_and_outlet_counts_and_drops_anything_else():
    import json, subprocess
    from pathlib import Path
    js = Path(__file__).resolve().parents[1] / "deploy" / "cloudflare" / "news.js"
    card = {"id": "a1", "ts": "2026-11-30T04:00:00Z", "title": "RBI keeps rate", "label": {"kind": "rbi_policy", "importance": "high"},
            "on": [{"symbol": "NIFTY", "n": 40, "big": 0.3, "chance": 0.12}], "outlets": 3}
    body = {"v": 1, "asof": "2026-11-30T04:05:00Z", "cards": [card, {**card, "id": "a2", "outlets": 1000}],
            "audit": {"very_sure_share": 0.38, "very_sure_agree": 0.96, "n": 400, "bands": [{"band": "0.9-1.0", "n": 150, "stated": 0.95, "actual": 0.94}, {"band": "<script>", "n": 1}], "evil": "x"}}
    code = f"import('{js.as_uri()}').then((m) => console.log(JSON.stringify(m.cleanIntel({json.dumps(body)}))))"
    out = json.loads(subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, check=True).stdout)
    by = {c["id"]: c for c in out["cards"]}
    assert by["a1"]["outlets"] == 3 and "outlets" not in by["a2"] and by["a1"]["on"][0]["chance"] == 0.12
    assert out["audit"]["very_sure_agree"] == 0.96 and len(out["audit"]["bands"]) == 1 and "evil" not in out["audit"]
