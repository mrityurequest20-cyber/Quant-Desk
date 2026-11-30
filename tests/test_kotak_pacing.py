"""Kotak's live poller finds Kotak's real rate from its own refusals (deploy/cloudflare/kotak.js): a refused cycle stops
asking and doubles the gap between requests; clean cycles narrow it back. 30 Nov 2026: 3,164 of 7,360 calls were
refused at a steady 22 a second, well under the documented 25."""
import json
import subprocess
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / "deploy" / "cloudflare" / "kotak.js"


def run(code: str):
    src = f"import('{JS.as_uri()}').then(async (K) => {{ {code} }})"
    return json.loads(subprocess.run(["node", "--input-type=module", "-e", src], capture_output=True, text=True, check=True).stdout)


def test_the_gap_doubles_on_a_refusal_and_narrows_back_after_clean_cycles():
    r = run("""const g = [K.MIN_GAP_MS]; for (const e of [3, 1, 1, 1, 1, 0, 0, 0]) g.push(K.nextGap(g[g.length - 1], e));
               let x = K.MAX_GAP_MS; for (let i = 0; i < 40; i++) x = K.nextGap(x, 0);
               console.log(JSON.stringify({ g, floor: x, min: K.MIN_GAP_MS, max: K.MAX_GAP_MS, bad: K.nextGap(NaN, 0) }));""")
    g = r["g"]
    assert g[1] == 90 and g[2] == 180 and g[3] == 360 and g[4] == r["max"] and g[5] == r["max"]      # doubled, capped
    assert g[6] < g[5] and g[7] < g[6] and r["floor"] == r["min"] and r["bad"] == r["min"]        # eased back to the floor


def test_a_refused_cycle_stops_asking_and_counts_the_rest_as_skipped_not_failed():
    r = run("""let n = 0; const fetchFn = async () => { n += 1; return new Response("{}", { status: 429 }); };
               const U = { quotes: Array.from({ length: 900 }, (_, i) => ({ n: "S" + i, s: "eq", g: "nse_cm", t: String(i) })), chains: [] };
               const p = new K.KotakPoller({ key: "k", fetchFn, now: () => 0, sleepFn: async () => {} });
               const c = await K.runCycle(p, U, 0);
               console.log(JSON.stringify({ asked: n, failed: c.failed, skipped: c.skipped, rate: c.errors.rate, planned: Math.min(K.MAX_CALLS, 36) }));""")
    assert r["asked"] <= 4 and r["failed"] == r["asked"] == r["rate"]           # only the calls already in flight (4 workers)
    assert r["skipped"] == 36 - r["asked"]                                       # the rest of the 36 planned were never sent


def test_the_poller_spaces_requests_by_the_gap_it_is_given():
    r = run("""const starts = []; const fetchFn = async () => { starts.push(performance.now()); return new Response("[]", { status: 200 }); };
               const U = { quotes: Array.from({ length: 150 }, (_, i) => ({ n: "S" + i, s: "eq", g: "nse_cm", t: String(i) })), chains: [] };
               await K.runCycle(new K.KotakPoller({ key: "k", fetchFn, gapMs: 120 }), U, 0);
               console.log(JSON.stringify({ n: starts.length, ok: starts.slice(1).every((t, i) => t - starts[i] >= 112) }));""")
    assert r["n"] == 6 and r["ok"]
