"""The Cloudflare Worker that serves the published site: its config is what Workers Builds needs, and the
Worker passes requests to GitHub Pages with live data uncached (run under Node when it's installed)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _config() -> dict:
    text = (ROOT / "wrangler.jsonc").read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))


def test_wrangler_config_is_deployable():
    c = _config()
    assert c["name"] == "quant-desk"                                # must match the Worker in the dashboard
    assert (ROOT / c["main"]).is_file()
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", c["compatibility_date"]) and c["compatibility_date"] >= "2024-11-11"
    assert c["vars"]["ORIGIN"].startswith("https://") and not c["vars"]["ORIGIN"].endswith("/")


def stage_worker(tmp_path):
    """The Worker and the watchdog and live relay it imports, in a folder Node reads as ES modules."""
    shutil.copyfile(ROOT / _config()["main"], tmp_path / "worker.mjs")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "watchdog.js", tmp_path / "watchdog.js")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "live.js", tmp_path / "live.js")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "kotak.js", tmp_path / "kotak.js")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "series.js", tmp_path / "series.js")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "paper.js", tmp_path / "paper.js")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "news.js", tmp_path / "news.js")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "candles.js", tmp_path / "candles.js")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "routes.js", tmp_path / "routes.js")
    shutil.copyfile(ROOT / "deploy" / "cloudflare" / "lens.js", tmp_path / "lens.js")
    for name in ("alerts.js", "alertbook.js", "livecore.js", "alertrules.js", "mcxhist.js", "posbook.js"):   # MarketLens alerts (alerts.js); MCX history (mcxhist.js)
        shutil.copyfile(ROOT / "deploy" / "cloudflare" / name, tmp_path / name)
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")


HARNESS = r"""
import worker from "./worker.mjs";
const calls = [];
globalThis.fetch = async (url, init) => {
  calls.push({ url: String(url), init });
  if (String(url).endsWith("/fonts")) {
    return new Response(null, { status: 301, headers: { location: "https://pages.example/Quant-Desk/fonts/" } });
  }
  return new Response("ok", { status: 200, headers: { "cache-control": "max-age=600", "content-type": "text/plain" } });
};
const env = { ORIGIN: "https://pages.example/Quant-Desk/" };
const last = () => calls[calls.length - 1];
const out = {};
let r = await worker.fetch(new Request("https://qd.example.workers.dev/data.json?t=1", { headers: { "if-none-match": '"e1"', cookie: "x=1" } }), env);
out.data = { status: r.status, cc: r.headers.get("cache-control"), url: last().url, cache: last().init.cache ?? null,
             inm: new Headers(last().init.headers).get("if-none-match"), cookie: new Headers(last().init.headers).get("cookie") };
r = await worker.fetch(new Request("https://qd.example.workers.dev/"), env);
out.root = { url: last().url, cc: r.headers.get("cache-control"), cache: last().init.cache ?? null, body: await r.text() };
r = await worker.fetch(new Request("https://qd.example.workers.dev/fonts"), env);
out.redirect = { status: r.status, location: r.headers.get("location") };
const n = calls.length;
r = await worker.fetch(new Request("https://qd.example.workers.dev/data.json", { method: "POST", body: "x" }), env);
out.post = { status: r.status, upstream: calls.length - n };
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_worker_passes_requests_to_pages(tmp_path):
    stage_worker(tmp_path)
    (tmp_path / "harness.mjs").write_text(HARNESS, encoding="utf-8")
    run = subprocess.run(["node", "harness.mjs"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    d = out["data"]
    assert d["url"] == "https://pages.example/Quant-Desk/data.json?t=1"          # path and query kept
    assert d["cache"] == "no-store" and d["cc"] == "no-cache"                    # live data: never edge-cached
    assert d["inm"] == '"e1"' and d["cookie"] is None                            # revalidation passes, cookies don't
    assert out["root"] == {"url": "https://pages.example/Quant-Desk/", "cc": "no-cache", "cache": "no-store", "body": "ok"}   # the app's page: never edge-cached
    assert out["redirect"] == {"status": 301, "location": "https://qd.example.workers.dev/fonts/"}   # stays on Cloudflare
    assert out["post"] == {"status": 405, "upstream": 0}



SCHED = r"""
import worker, { dispatchScheduler } from "./worker.mjs";
const calls = [];
globalThis.fetch = async (url, init) => { calls.push({ url: String(url), init }); return new Response(null, { status: 204 }); };
const out = {};
out.none = await dispatchScheduler({});
out.calls_none = calls.length;
out.ok = await dispatchScheduler({ GH_DISPATCH_TOKEN: "t0k" });
const c = calls[0];
out.url = c.url; out.method = c.init.method; out.body = JSON.parse(c.init.body);
out.auth = new Headers(c.init.headers).get("authorization");
const logs = []; console.log = (m) => logs.push(m);
await worker.scheduled({ cron: "*/10 2-9 * * MON-FRI" }, { GH_DISPATCH_TOKEN: "t0k" }, {});
globalThis.fetch = async () => new Response(JSON.stringify({ message: "Resource not accessible by personal access token" }),
  { status: 403, headers: { "x-accepted-github-permissions": "actions=write" } });
out.refused = await dispatchScheduler({ GH_DISPATCH_TOKEN: "github_pat_" + "x".repeat(82) + "\n" });
process.stdout.write(JSON.stringify({ ...out, log: logs[0] }) + "\n");
"""


def test_cron_triggers_start_the_desk_scheduler():
    c = _config()
    # every 10 minutes AROUND THE CLOCK, every day (three crons that tile the 24 UTC hours, so no minute fires twice and the watchdog's alerts are never doubled)
    # (Cloudflare cron is UTC, and its weekday 1 is SUNDAY: numeric days are refused here so "1-5" can't silently mean Sunday-Thursday again)
    # plus 15:25 / 15:45 IST (09:55 / 10:15 UTC) Mon-Fri, which start collect-wide.yml on time (F-19-2): five, the free limit
    assert c["triggers"]["crons"] == ["*/10 2-9 * * *", "*/10 10-16 * * *", "*/10 0-1,17-23 * * *", "55 9 * * MON-FRI", "15 10 * * MON-FRI"]
    ten = [x for x in c["triggers"]["crons"] if x.startswith("*/10 ")]
    hours = sorted(h for x in ten for part in x.split()[1].split(",") for h in range(int(part.split("-")[0]), int(part.split("-")[-1]) + 1))
    assert hours == list(range(24))                                                                  # every hour covered once: no gap at night, no double firing
    for cron in c["triggers"]["crons"]:
        dow = cron.split()[4]
        assert dow == "*" or dow.replace("-", "").replace(",", "").isalpha(), cron


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_worker_dispatches_the_scheduler(tmp_path):
    stage_worker(tmp_path)
    (tmp_path / "sched.mjs").write_text(SCHED, encoding="utf-8")
    run = subprocess.run(["node", "sched.mjs"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["none"]["ok"] is False and "GH_DISPATCH_TOKEN" in out["none"]["why"] and out["calls_none"] == 0
    assert out["ok"] == {"ok": True, "why": "GitHub answered 204"}
    assert out["url"] == "https://api.github.com/repos/mrityurequest20-cyber/Quant-Desk/actions/workflows/scheduler.yml/dispatches"
    assert out["method"] == "POST" and out["body"] == {"ref": "main"} and out["auth"] == "Bearer t0k"
    assert out["log"].startswith("desk scheduler dispatched")
    why = out["refused"]["why"]                                    # a refusal says why, and which token kind, never the token
    assert out["refused"]["ok"] is False and why.startswith("GitHub answered 403: Resource not accessible")
    assert "(needs actions=write)" in why and "fine-grained token, 93 characters" in why and "xxxx" not in why


COLLECT = r"""
import worker from "./worker.mjs";
const calls = [];
globalThis.fetch = async (url, init) => { calls.push({ url: String(url), body: JSON.parse(init.body), auth: new Headers(init.headers).get("authorization") });
  return new Response(null, { status: 204 }); };
const logs = []; console.log = (m) => logs.push(m);
const env = { GH_DISPATCH_TOKEN: "t0k" };
// a fixed firing time (Tue 24 Nov 2026, 12:05 IST) that no watchdog slot uses: on the wall clock a Saturday 09:00 run
// also fired the weekly digest, adding log lines and GitHub calls this test does not expect
const T0 = Date.parse("2026-11-24T06:35:00Z");
for (const cron of ["55 9 * * MON-FRI", "15 10 * * MON-FRI", "*/10 2-9 * * MON-FRI", "0 12 * * SUN"]) await worker.scheduled({ cron, scheduledTime: T0 }, env, {});
await worker.scheduled({ cron: "55 9 * * MON-FRI", scheduledTime: T0 }, {}, {});          // no token: logs why, calls nothing
process.stdout.write(JSON.stringify({ calls, logs }) + "\n");
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_worker_starts_collect_wide_on_time_and_the_scheduler_as_before(tmp_path):
    """F-19-2: GitHub's cron ran collect-wide.yml 4.5 hours late and the 15:25 stock snapshot (live book only) was lost."""
    stage_worker(tmp_path)
    (tmp_path / "collect.mjs").write_text(COLLECT, encoding="utf-8")
    run = subprocess.run(["node", "collect.mjs"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    base = "https://api.github.com/repos/mrityurequest20-cyber/Quant-Desk/actions/workflows/"
    got = [(c["url"], c["body"]) for c in out["calls"]]
    assert got == [
        (base + "collect-wide.yml/dispatches", {"ref": "main", "inputs": {"step": "stocks"}}),      # 15:25 IST
        (base + "collect-wide.yml/dispatches", {"ref": "main", "inputs": {"step": "minutes"}}),     # 15:45 IST
        (base + "scheduler.yml/dispatches", {"ref": "main"}),                                       # unchanged, no inputs
        (base + "scheduler.yml/dispatches", {"ref": "main"}),                                       # the Sunday token check
    ]
    assert all(c["auth"] == "Bearer t0k" for c in out["calls"])
    assert out["logs"][0].startswith("collect-wide stocks dispatched") and out["logs"][1].startswith("collect-wide minutes dispatched")
    assert out["logs"][2].startswith("desk scheduler dispatched")
    assert out["logs"][4].startswith("collect-wide stocks not dispatched") and "GH_DISPATCH_TOKEN" in out["logs"][4]


def test_the_collect_wide_crons_match_the_workflows_own_schedule():
    """The Worker's two crons are the same UTC times as collect-wide.yml's schedule (15:25 and 15:45 IST), and the step names
    are the workflow's own dispatch inputs, so a change to one cannot silently drift from the other."""
    import re
    wf = (ROOT / ".github" / "workflows" / "collect-wide.yml").read_text(encoding="utf-8")
    sched = set(re.findall(r'cron:\s*"([^"]+)"', wf))
    worker = (ROOT / _config()["main"]).read_text(encoding="utf-8")
    crons = dict(re.findall(r'"([^"]+)":\s*"(stocks|minutes)"', worker.split("COLLECT_CRONS")[1].split("\n")[0]))
    assert crons == {"55 9 * * MON-FRI": "stocks", "15 10 * * MON-FRI": "minutes"}
    assert {c.replace("MON-FRI", "1-5") for c in crons} == sched                    # GitHub numbers Mon-Fri 1-5, Cloudflare by name
    assert "stocks | minutes" in wf                                                  # the workflow_dispatch step input the Worker sets


KEEPALIVE = r"""
import worker from "./worker.mjs";
const gh = [];
// only workflow dispatches are the test's business; other calls (the alerts' site files, since alerts run without a phone topic) answer 404
globalThis.fetch = async (url, init) => { const u = String(url); if (!u.includes("/workflows/")) return new Response("{}", { status: 404 }); gh.push(u.split("/workflows/")[1]); return new Response(null, { status: 204 }); };
console.log = () => {};
const secrets = { LIVE_INGEST_TOKEN: "i".repeat(30), LIVE_READ_TOKEN: "r".repeat(30), KOTAK_CONSUMER_KEY: "k".repeat(20), GH_DISPATCH_TOKEN: "t0k" };
const stub = (need) => ({ idFromName: () => "b", get: () => ({ fetch: async (u) => new Response(JSON.stringify(String(u).endsWith("needs-universe") ? { need } : { ok: true })) }) });
const T0 = Date.parse("2026-11-24T06:35:00Z");       // a fixed firing time no watchdog slot uses (see COLLECT)
const out = {};
// 1. the poller is on and its universe is stale: the cron re-arms it and dispatches the universe workflow, besides the desk scheduler
let pending = []; gh.length = 0;
await worker.scheduled({ cron: "*/10 2-9 * * MON-FRI", scheduledTime: T0 }, { ...secrets, LIVE: stub(true) }, { waitUntil: (p) => pending.push(p) });
await Promise.all(pending);
out.stale = [...gh];
// 2. not stale: no universe dispatch
pending = []; gh.length = 0;
await worker.scheduled({ cron: "*/10 2-9 * * MON-FRI", scheduledTime: T0 }, { ...secrets, LIVE: stub(false) }, { waitUntil: (p) => pending.push(p) });
await Promise.all(pending);
out.fresh = [...gh];
// 3. the live object HANGS: scheduled() still returns and the desk scheduler was still dispatched (the live path is never awaited)
gh.length = 0;
const hang = { idFromName: () => "b", get: () => ({ fetch: () => new Promise(() => {}) }) };
const done = await Promise.race([worker.scheduled({ cron: "*/10 2-9 * * MON-FRI", scheduledTime: T0 }, { ...secrets, LIVE: hang }, { waitUntil: () => {} }).then(() => "returned"), new Promise((r) => setTimeout(() => r("held up"), 3000))]);
out.hang = { done, gh: [...gh] };
// 4. no ctx, no LIVE binding, a throwing LIVE: nothing breaks
let err = null;
try {
  await worker.scheduled({ cron: "*/10 2-9 * * MON-FRI", scheduledTime: T0 }, secrets, undefined);
  await worker.scheduled({ cron: "*/10 2-9 * * MON-FRI", scheduledTime: T0 }, { ...secrets, LIVE: { idFromName: () => { throw new Error("no"); }, get: () => { throw new Error("no"); } } }, { waitUntil: (p) => p });
} catch (e) { err = String(e); }
out.err = err;
process.stdout.write(JSON.stringify(out) + "\n");
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_cron_keeps_the_live_poller_going_without_ever_holding_up_the_desks_alarm_clock(tmp_path):
    stage_worker(tmp_path)
    (tmp_path / "keep.mjs").write_text(KEEPALIVE, encoding="utf-8")
    run = subprocess.run(["node", "keep.mjs"], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert sorted(out["stale"]) == ["kotak-universe.yml/dispatches", "scheduler.yml/dispatches"]
    assert out["fresh"] == ["scheduler.yml/dispatches"]
    assert out["hang"]["done"] == "returned" and "scheduler.yml/dispatches" in out["hang"]["gh"]
    assert out["err"] is None
