"""MCX price history from Fyers for MarketLens (quantdesk/data/fyers_history.py -> the relay's /live/mcxhist,
deploy/cloudflare/mcxhist.js): licensed data, kept in the private relay and read only with the owner's key."""
import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from quantdesk.data import fyers_feed as F
from quantdesk.data import fyers_history as FH

ROOT = Path(__file__).resolve().parents[1]


def ts(day):
    return int(dt.datetime.fromisoformat(day + "T00:00:00+05:30").timestamp())


def test_candles_are_read_by_ist_day_and_bad_rows_dropped():
    obj = {"s": "ok", "candles": [[ts("2026-11-26"), 6000, 6100, 5950, 6050, 12345, 99000], [ts("2026-11-27"), 6050, 6080, 6000, 6020, 1000],
                                  [ts("2026-11-28"), 0, 1, 1, 1, 1], [ts("2026-11-29"), 10, 9, 11, 10, 1], ["x"], None]}
    assert FH.parse_candles(obj) == [["2026-11-26", 6000.0, 6100.0, 5950.0, 6050.0, 12345.0, 99000], ["2026-11-27", 6050.0, 6080.0, 6000.0, 6020.0, 1000.0, None]]
    assert FH.parse_candles({"s": "error"}) == [] and FH.parse_candles(None) == []


def test_each_run_refreshes_two_years_and_fills_one_older_year():
    today = dt.date(2026, 11, 28)
    assert FH.plan_years(set(), today) == [2026, 2025, 2024]
    assert FH.plan_years({2026, 2025, 2024, 2023}, today) == [2026, 2025, 2022]
    assert FH.plan_years(set(range(2019, 2027)), today) == [2026, 2025]
    assert FH.year_range(2026, today) == ("2026-01-01", "2026-11-28")


class FakeFD:
    def __init__(self, block_after=None):
        self.calls, self.block_after = [], block_after

    def get(self, path, params):
        assert path == "/history" and params["cont_flag"] == "1" and params["resolution"] == "D"
        self.calls.append((params["symbol"], params["range_from"]))
        if self.block_after is not None and len(self.calls) > self.block_after:
            raise F.Blocked()
        y = int(params["range_from"][:4])
        return {"s": "ok", "candles": [[ts(f"{y}-03-02"), 100, 110, 95, 105, 10], [ts(f"{y}-03-03"), 105, 108, 101, 107, 11]]}


class FakeRelay:
    def __init__(self):
        self.held, self.posts = {}, []

    def __call__(self, req, timeout=None):
        assert req.full_url == "https://relay.example/live/mcxhist/ingest" and req.get_header("Authorization") == "Bearer " + "i" * 30
        b = json.loads(req.data)
        self.posts.append(b)
        ys = self.held.setdefault(b["name"], set())
        ys.update(int(r[0][:4]) for r in b["rows"])
        body = json.dumps({"ok": True, "years": sorted(ys)}).encode()

        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s, n=None): return body
        return R()


def test_run_sends_rows_to_the_relay_and_stops_for_the_day_on_a_rate_limit():
    relay, fd = FakeRelay(), FakeFD()
    rep = FH.run(fd, {"CRUDEOIL": "MCX:CRUDEOIL26DECFUT", "GOLD": "MCX:GOLD26DECFUT"}, "https://relay.example", "i" * 30, dt.date(2026, 11, 28), opener=relay, say=lambda *_: None)
    assert rep == {"commodities": 2, "calls": 6, "rows": 12, "errors": 0}
    assert relay.held["CRUDEOIL"] == {2024, 2025, 2026}
    assert [p for p in relay.posts if p["rows"] == []][0]["name"] == "CRUDEOIL"          # it first asks what is held
    relay2, fd2 = FakeRelay(), FakeFD(block_after=2)
    rep2 = FH.run(fd2, {"CRUDEOIL": "X", "GOLD": "Y"}, "https://relay.example", "i" * 30, dt.date(2026, 11, 28), opener=relay2, say=lambda *_: None)
    assert rep2["errors"] == 1 and len(fd2.calls) == 3 and "GOLD" not in relay2.held


def test_history_is_a_market_data_path_and_no_account_path_is():
    assert "/history" in F.FyersData.PATHS
    with pytest.raises(ValueError):
        F.FyersData("A-100", "t").get("/orders", {})


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_relay_keeps_history_by_year_and_serves_it_only_with_the_read_key(tmp_path):
    for f in ("mcxhist.js", "posbook.js",):
        shutil.copy(ROOT / "deploy" / "cloudflare" / f, tmp_path / f)
    harness = r"""
import { McxHistBook, cleanRows } from "./mcxhist.js";
const store = new Map();
const state = { storage: { get: async (k) => store.get(k), put: async (k, v) => { store.set(k, JSON.parse(JSON.stringify(v))); } } };
const b = new McxHistBook(state);
const call = async (method, path, body) => (await b.handle(new Request("https://live" + path, { method, ...(body ? { body: JSON.stringify(body) } : {}) }), new URL("https://live" + path), 1000)).json();
const out = {};
out.ask = await call("POST", "/mcxhist/ingest", { name: "crudeoil", rows: [] });
out.put1 = await call("POST", "/mcxhist/ingest", { name: "CRUDEOIL", rows: [["2025-12-31", 1, 2, 0.5, 1.5, 10, null], ["2026-01-02", 1.5, 2, 1, 1.8, 5, 7], ["2026-01-03", 1, 0.5, 2, 1, 1], ["bad", 1, 1, 1, 1, 1]] });
out.put2 = await call("POST", "/mcxhist/ingest", { name: "CRUDEOIL", rows: [["2026-01-02", 1.5, 2.2, 1, 1.9, 6, 8]] });
out.bad = await call("POST", "/mcxhist/ingest", { name: "../x", rows: [] });
out.names = await call("GET", "/mcxhist");
out.rows = await call("GET", "/mcxhist?name=CRUDEOIL");
out.none = await call("GET", "/mcxhist?name=GOLD");
out.keys = [...store.keys()].sort();
out.clean_cap = cleanRows(Array(500).fill(["2026-01-05", 1, 1, 1, 1, 1])).length;
process.stdout.write(JSON.stringify(out));
"""
    (tmp_path / "h.mjs").write_text(harness)
    out = json.loads(subprocess.run(["node", "h.mjs"], cwd=tmp_path, capture_output=True, text=True, check=True, timeout=60).stdout)
    assert out["ask"]["years"] == [] and out["put1"] == {"ok": True, "name": "CRUDEOIL", "n": 2, "years": [2025, 2026]}
    assert out["put2"]["years"] == [2025, 2026] and out["bad"]["error"] == "not a commodity name"
    assert out["names"]["names"]["CRUDEOIL"]["years"] == [2025, 2026]
    assert [r[0] for r in out["rows"]["rows"]] == ["2025-12-31", "2026-01-02"] and out["rows"]["rows"][1][4] == 1.9      # the newest write wins
    assert out["none"]["rows"] == [] and out["keys"] == ["mh:CRUDEOIL:2025", "mh:CRUDEOIL:2026", "mh:index"] and out["clean_cap"] == 400


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_route_needs_the_ingest_key_to_write_and_the_read_key_to_read(tmp_path):
    harness = r"""
import { handleLive } from "./live.js";
const seen = [];
const stub = { fetch: async (u, init = {}) => { seen.push([init.method || "GET", new URL(u).pathname + new URL(u).search]); return new Response('{"ok":true}'); } };
const env = { LIVE: { idFromName: () => "b", get: () => stub }, LIVE_READ_TOKEN: "r".repeat(30), LIVE_INGEST_TOKEN: "i".repeat(30), KOTAK_CONSUMER_KEY: "" };
const req = (m, p, key, body) => new Request("https://x" + p, { method: m, headers: key ? { authorization: "Bearer " + key } : {}, ...(body ? { body } : {}) });
const out = {
  read_nokey: (await handleLive(req("GET", "/live/mcxhist"), env)).status,
  read_ingestkey: (await handleLive(req("GET", "/live/mcxhist", "i".repeat(30)), env)).status,
  read_ok: (await handleLive(req("GET", "/live/mcxhist?name=GOLD", "r".repeat(30)), env)).status,
  write_readkey: (await handleLive(req("POST", "/live/mcxhist/ingest", "r".repeat(30), "{}"), env)).status,
  write_ok: (await handleLive(req("POST", "/live/mcxhist/ingest", "i".repeat(30), '{"name":"GOLD","rows":[]}'), env)).status,
  write_notjson: (await handleLive(req("POST", "/live/mcxhist/ingest", "i".repeat(30), "nope"), env)).status,
  put: (await handleLive(req("PUT", "/live/mcxhist", "r".repeat(30)), env)).status,
  seen };
process.stdout.write(JSON.stringify(out));
"""
    for f in Path(ROOT / "deploy" / "cloudflare").glob("*.js"):
        shutil.copy(f, tmp_path / f.name)
    (tmp_path / "h.mjs").write_text(harness)
    out = json.loads(subprocess.run(["node", "h.mjs"], cwd=tmp_path, capture_output=True, text=True, check=True, timeout=60).stdout)
    assert (out["read_nokey"], out["read_ingestkey"], out["read_ok"]) == (401, 401, 200)
    assert (out["write_readkey"], out["write_ok"], out["write_notjson"], out["put"]) == (401, 200, 400, 405)
    assert out["seen"] == [["GET", "/mcxhist?name=GOLD"], ["POST", "/mcxhist/ingest"]]
