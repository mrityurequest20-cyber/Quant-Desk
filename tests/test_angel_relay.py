"""Angel One as the relay's second source behind Kite (owner, 30 Nov 2026): Kite's price is checked against Angel One's when Angel One's
is fresh, else Kotak's; KOTAK_POLL "off" stops the Kotak poller; and with Kotak off the day's agreement tally still runs, from Kite's pushes."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
import { LiveBoard } from "./live.mjs";
const out = {};
let now = Date.UTC(2026, 11, 1, 5, 0);                 // Tue 1 Dec 2026 10:30 IST
const state = () => { const mem = new Map(); return { storage: { get: async (k) => mem.get(k), put: async (k, v) => { mem.set(k, JSON.parse(JSON.stringify(v))); }, getAlarm: async () => null, setAlarm: async () => {} }, blockConcurrencyWhile: async (fn) => fn() }; };
const mk = async (env) => { const b = new LiveBoard(state(), { LIVE_INGEST_TOKEN: "i".repeat(32), LIVE_READ_TOKEN: "r".repeat(32), KOTAK_CONSUMER_KEY: "k".repeat(24), ...env }); b.now = () => now; await b.ready; return b; };
// Angel One preferred: Kite agrees with Angel One and not with Kotak, so no disagreement is counted
const b = await mk({});
b.put("NIFTY", "z", { ltp: 25800, s: "idx" }); b.put("NIFTY", "a", { ltp: 25801, s: "idx" }); b.put("NIFTY", "k", { ltp: 26500, s: "idx" });
b.put("RELIANCE", "z", { ltp: 1500, s: "eq" }); b.put("RELIANCE", "k", { ltp: 1500.5, s: "eq" });          // no Angel One price: Kotak stands in
b.put("TCS", "z", { ltp: 3000, s: "eq" }); b.put("TCS", "a", { ltp: 3090, s: "eq" });                      // Angel One 3% away: a disagreement
const h = b.health(now);
out.pref = { both: h.both, disagree: h.disagree, kotakOn: b.kotakConfigured(), sources: Object.keys(h.sources).sort() };
// KOTAK_POLL off: no polling, and the tally runs once a minute from Kite's pushes (fetch)
const off = await mk({ KOTAK_POLL: "off" });
off.put("NIFTY", "z", { ltp: 25800, s: "idx" }); off.put("NIFTY", "a", { ltp: 25802, s: "idx" });
await off.fetch(new Request("https://live/positioning"));
await off.fetch(new Request("https://live/positioning"));                              // the same minute: not counted twice
now += 61000;
off.put("NIFTY", "z", { ltp: 25810, s: "idx" }); off.put("NIFTY", "a", { ltp: 25811, s: "idx" });
await off.fetch(new Request("https://live/positioning"));
out.off = { kotakOn: off.kotakConfigured(), cycles: off.agree.cycles, both: off.agree.both, peakA: off.agree.peak.a || null };
const on = await mk({ KOTAK_POLL: "on" });
out.onCase = { kotakOn: on.kotakConfigured() };
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def out(tmp_path_factory):
    if shutil.which("node") is None:
        pytest.skip("Node is not installed")
    d = tmp_path_factory.mktemp("angelrelay")
    for f in ("live.js", "livecore.js", "kotak.js", "series.js", "paper.js", "news.js", "alertbook.js", "mcxhist.js", "posbook.js", "candles.js", "routes.js"):
        shutil.copyfile(ROOT / "deploy" / "cloudflare" / f, d / ("live.mjs" if f == "live.js" else f))
    (d / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (d / "run.mjs").write_text(HARNESS, encoding="utf-8")
    r = subprocess.run(["node", "run.mjs"], cwd=d, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_kite_is_checked_against_angel_one_first_and_kotak_only_when_angel_one_has_no_fresh_price(out):
    p = out["pref"]
    assert p["both"] == 3 and p["disagree"] == 1 and p["kotakOn"] is True and {"z", "a", "k"} <= set(p["sources"])


def test_kotak_poll_off_stops_the_poller_and_the_tally_runs_from_kites_pushes_once_a_minute(out):
    assert out["off"]["kotakOn"] is False and out["off"]["cycles"] == 2 and out["off"]["both"] == 2 and out["off"]["peakA"] == {"idx": 1}
    assert out["onCase"]["kotakOn"] is True


def test_the_routes_put_angel_one_second_for_every_nse_segment_in_both_tables():
    from quantdesk.config import Config
    routes = Config.load(ROOT / "config" / "quantdesk.yaml").get("feeds.routes")
    for seg in ("idx", "eq", "fut", "opt"):
        assert routes[seg][:2] == ["z", "a"]
    wr = (ROOT / "wrangler.jsonc").read_text()
    assert '"KOTAK_POLL": "on"' in wr


def test_the_stored_daily_tally_keeps_angel_ones_coverage(tmp_path):
    """The per-day tally is cleaned on every restore; until 4 Dec 2026 the cleaning kept only Kite's and Kotak's buckets, so each
    finished day lost Angel One's. It is kept now, and a day without one is unchanged."""
    d = tmp_path / "c"
    d.mkdir()
    for f in ("live.js", "livecore.js", "kotak.js", "series.js", "paper.js", "news.js", "alertbook.js", "mcxhist.js", "posbook.js", "candles.js", "routes.js"):
        shutil.copyfile(ROOT / "deploy" / "cloudflare" / f, d / ("live.mjs" if f == "live.js" else f))
    (d / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (d / "run.mjs").write_text('import { cleanAgree } from "./live.mjs";\n'
                               'const day = { day: "2026-12-03", cycles: 5, peak: { z: { eq: 3 }, k: { eq: 2 }, a: { eq: 236, opt: 1052 } } };\n'
                               'const old = { day: "2026-11-27", cycles: 5, peak: { z: { eq: 3 }, k: { eq: 2 } } };\n'
                               'console.log(JSON.stringify(cleanAgree({ days: { "2026-12-03": day, "2026-11-27": old } })));\n', encoding="utf-8")
    r = subprocess.run(["node", "run.mjs"], cwd=d, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["days"]["2026-12-03"]["peak"]["a"] == {"eq": 236, "opt": 1052}
    assert out["days"]["2026-11-27"]["peak"] == {"z": {"eq": 3}, "k": {"eq": 2}}
