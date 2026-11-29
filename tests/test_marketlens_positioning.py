"""MarketLens positioning through the day: LiveCore.positioning / posEvents (marketlens/web/livecore.js, copied to the Worker)
and the relay's recorder (deploy/cloudflare/posbook.js) behind /live/positioning. Display only, read with the owner's key."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

# 1 Dec 2026, 10:00 IST
NOW = 1796099400000


def run_cjs(code):
    pre = f"const L = require({json.dumps(str(ROOT / 'marketlens/web/livecore.js'))});\nconst NOW = {NOW};\n"
    r = subprocess.run(["node", "-e", pre + code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


BOARD = """
const q = (ltp, oi, age = 5) => ({ ltp, oi, age_s: age });
const board = {
  NIFTY: q(26010, 0), "NIFTY-FUT": q(26080, 1500000),
  NIFTY04DEC2625900CE: q(180, 100000), NIFTY04DEC2625900PE: q(60, 400000),
  NIFTY04DEC2626000CE: q(120, 300000), NIFTY04DEC2626000PE: q(110, 200000),
  NIFTY04DEC2626100CE: q(80, 500000), NIFTY04DEC2626100PE: q(170, 50000),
  NIFTY11DEC2626000CE: q(220, 70000), NIFTY11DEC2626000PE: q(200, 90000),
  NIFTY04DEC2626200CE: q(50, 999999, 900),                 // too old: not read
};
"""


def test_positioning_reads_the_front_expiry_walls_max_pain_and_the_future():
    r = run_cjs(BOARD + "console.log(JSON.stringify(L.positioning(board, 'NIFTY', NOW)))")
    assert r["expiry"] == "2026-12-04" and r["spot"] == 26010 and r["fut"] == 26080 and r["fut_oi"] == 1500000
    assert (r["c_oi"], r["p_oi"]) == (900000, 650000)                     # the stale 26200 call is not counted
    assert (r["cw"], r["pw"]) == (26100, 25900)                           # most calls at or above the price, most puts at or below
    assert r["mp"] == 26000 and (r["c_all"], r["p_all"]) == (970000, 740000) and r["t"] == NOW // 60000


def test_positioning_is_null_when_nothing_is_live():
    r = run_cjs(BOARD + "for (const k in board) board[k].age_s = 999; console.log(JSON.stringify(L.positioning(board, 'NIFTY', NOW)))")
    assert r is None


def test_events_ignore_a_flicker_and_report_a_held_change_once_with_its_first_minute():
    code = """
const t0 = Math.floor(NOW / 60000);
const row = (i, cw, pw, c, p, fut, foi) => L.posRow({ t: t0 + i, spot: 26000, fut, fut_oi: foi, c_oi: c, p_oi: p, cw, pw, mp: 26000, c_all: 0, p_all: 0, age: 5 });
const rows = [];
for (let i = 0; i < 30; i++) {
  const cw = i === 5 ? 26200 : i >= 12 ? 26200 : 26100;                  // one-minute flicker at 5, a real move from 12
  const p = i >= 20 ? 1100 : 900;                                        // puts overtake calls (1000) from minute 20
  const fut = i < 15 ? 26080 + i : 26080 - (i - 14) * 5;                 // up, then down
  rows.push(row(i, cw, 25900, 1000, p, fut, 1500000 + i * 1000));
}
console.log(JSON.stringify({ ev: L.posEvents(rows, { fut: 26050, oi: 1400000 }).map((e) => [e.t - t0, e.kind, e.text]) }));
"""
    ev = run_cjs(code)["ev"]
    assert [e for e in ev if e[1] == "call_wall"] == [[12, "call_wall", "Call wall moved 26,100 → 26,200"]]
    assert [e[0] for e in ev if e[1] == "pcr"] == [20] and not any(e[1] == "put_wall" for e in ev)
    bu = [e for e in ev if e[1] == "buildup"]
    assert len(bu) == 1 and bu[0][2] == "Futures read changed: Long build-up → Short build-up"


def test_buildup_labels():
    r = run_cjs("console.log(JSON.stringify([L.buildup(0.01, 0.02), L.buildup(-0.01, 0.02), L.buildup(0.01, -0.02), L.buildup(-0.01, -0.02), L.buildup(NaN, 1)]))")
    assert r == ["Long build-up", "Short build-up", "Short covering", "Long unwinding", None]


def _stage(tmp_path):
    for f in ("posbook.js", "livecore.js"):
        shutil.copy(ROOT / "deploy" / "cloudflare" / f, tmp_path / f)


def test_the_recorder_takes_one_row_a_minute_resets_by_day_caps_and_checks_storage(tmp_path):
    _stage(tmp_path)
    harness = BOARD + r"""
import { PosBook, MAX_SYMS } from "./posbook.js";
const L = globalThis.LiveCore, NOW = """ + str(NOW) + r""";
const out = {};
const b = new PosBook();
out.first = b.record(board, NOW);
out.same_minute = b.record(board, NOW + 20000);
out.next = b.record(board, NOW + 61000);
out.view = b.view("NIFTY", NOW + 61000);
out.names = [...b.m.keys()];
// a new day starts empty
b.record(board, NOW + 86400000);
out.next_day_rows = b.view("NIFTY", NOW + 86400000).rows.length;
// the cap: many underlyings, NIFTY (priority) always kept
const big = { ...board };
for (let i = 0; i < MAX_SYMS + 20; i++) { big["S" + i] = q(100, 0); big["S" + i + "04DEC26100CE"] = q(5, 1000 + i); }
const c = new PosBook();
c.record(big, NOW);
out.capped = c.m.size; out.has_nifty = c.m.has("NIFTY");
// storage round trip, and bad rows refused
const store = new Map();
const storage = { get: async (k) => (Array.isArray(k) ? new Map(k.filter((x) => store.has(x)).map((x) => [x, store.get(x)])) : store.get(k)), put: async (k, v) => { store.set(k, JSON.parse(JSON.stringify(v))); }, delete: async (k) => { store.delete(k); } };
await b.maybeFlush(storage, NOW + 10 * 60000);
const v = store.get("pos:NIFTY"); v.rows.push(["x"]); v.rows.push(v.rows[0]); store.set("pos:NIFTY", v);
store.set("pos:index", ["NIFTY", "../evil"]);
const d = new PosBook(); await d.load(storage);
out.loaded = d.m.get("NIFTY").rows.length; out.loaded_names = [...d.m.keys()];
const res = await b.handle(new Request("https://live/positioning?name=NIFTY"), new URL("https://live/positioning?name=NIFTY"), NOW + 86400000);
out.http = (await res.json()).cols;
process.stdout.write(JSON.stringify(out));
"""
    harness = harness.replace("const q = (ltp", "const q = (ltp", 1)
    (tmp_path / "h.mjs").write_text("import './livecore.js';\n" + harness)
    out = json.loads(subprocess.run(["node", "h.mjs"], cwd=tmp_path, capture_output=True, text=True, check=True, timeout=60).stdout)
    assert (out["first"], out["same_minute"], out["next"]) == (1, 0, 1)
    assert len(out["view"]["rows"]) == 2 and out["view"]["expiry"] == "2026-12-04" and out["names"] == ["NIFTY"]
    assert out["next_day_rows"] == 1
    assert out["capped"] == 80 and out["has_nifty"]
    assert out["loaded"] == 1 and out["loaded_names"] == ["NIFTY"]                # the bad row and the repeated minute are dropped
    assert out["http"][:3] == ["t", "spot", "fut"]


def test_the_route_needs_the_read_key(tmp_path):
    for f in Path(ROOT / "deploy" / "cloudflare").glob("*.js"):
        shutil.copy(f, tmp_path / f.name)
    harness = r"""
import { handleLive } from "./live.js";
const seen = [];
const stub = { fetch: async (u) => { seen.push(new URL(u).pathname + new URL(u).search); return new Response('{"ok":true}'); } };
const env = { LIVE: { idFromName: () => "b", get: () => stub }, LIVE_READ_TOKEN: "r".repeat(30), LIVE_INGEST_TOKEN: "i".repeat(30), KOTAK_CONSUMER_KEY: "" };
const req = (p, key, m = "GET") => new Request("https://x" + p, { method: m, headers: key ? { authorization: "Bearer " + key } : {} });
const out = { nokey: (await handleLive(req("/live/positioning?name=NIFTY"), env)).status,
  ingest: (await handleLive(req("/live/positioning?name=NIFTY", "i".repeat(30)), env)).status,
  ok: (await handleLive(req("/live/positioning?name=NIFTY", "r".repeat(30)), env)).status,
  bad: (await handleLive(req("/live/positioning?name=..%2Fx", "r".repeat(30)), env)).status,
  post: (await handleLive(req("/live/positioning", "r".repeat(30), "POST"), env)).status, seen };
process.stdout.write(JSON.stringify(out));
"""
    (tmp_path / "h.mjs").write_text(harness)
    out = json.loads(subprocess.run(["node", "h.mjs"], cwd=tmp_path, capture_output=True, text=True, check=True, timeout=60).stdout)
    assert (out["nokey"], out["ingest"], out["ok"], out["bad"], out["post"]) == (401, 401, 200, 400, 405)
    assert out["seen"] == ["/positioning?name=NIFTY"]


def test_positioning_alerts_fire_once_for_fresh_changes_and_respect_scope_and_switches():
    code = """
const A = require(""" + json.dumps(str(ROOT / "marketlens/web/alertrules.js")) + """);
const t0 = Math.floor(NOW / 60000);
const rows = [];
for (let i = 0; i < 60; i++) rows.push(L.posRow({ t: t0 - 59 + i, spot: 26000, fut: 26080 - (i >= 40 ? (i - 39) * 10 : -i), fut_oi: 1500000 + i * 1000,
  c_oi: 1000, p_oi: 900, cw: i >= 45 ? 26200 : 26100, pw: 25900, mp: 26000, c_all: 0, p_all: 0, age: 5 }));
const old = rows.map((r) => { const a = r.slice(); a[0] -= 120; return a; });                  // the same day shifted two hours back: stale
const ov = { universe: [{ symbol: "NIFTY", kind: "index" }, { symbol: "RELIANCE", kind: "stock" }],
  live_base: { NIFTY: { kind: "index", fut: { fut: 26050, near_oi: 1400000, fut_expiry: "2026-12-29" } } } };
const ev = (pos, rules) => A.evaluate({}, ov, rules || [], NOW, { nse: true, pos }).map((a) => a.key);
console.log(JSON.stringify({ now: ev({ NIFTY: rows }), stale: ev({ NIFTY: old }), stock: ev({ RELIANCE: rows }),
  stock_all: ev({ RELIANCE: rows }, [{ id: "pos_walls", scope: "all" }]), off: ev({ NIFTY: rows }, [{ id: "pos_walls", on: false }, { id: "pos_buildup", on: false }]) }));
"""
    out = run_cjs(code)
    assert len(out["now"]) == 2 and any(":pos_walls:NIFTY:call_wall:" in k and k.endswith(":26200") for k in out["now"])
    assert any(":pos_buildup:NIFTY:buildup:" in k and k.endswith(":Short build-up") for k in out["now"])
    assert out["stale"] == [] and out["stock"] == [] and out["off"] == []
    assert len(out["stock_all"]) == 1 and ":pos_walls:RELIANCE:call_wall:" in out["stock_all"][0]
