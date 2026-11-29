"""The strategy analyser (web/payoff.js): payoffs, break-evens, bounds, the probability of profit and the Greeks, against
values worked out by hand."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

CTX = {"F": 25000.0, "T": 30 / 365, "lot": 65, "ivAtm": 0.15, "smile": [[23000, 0.20], [25000, 0.15], [27000, 0.14]], "days": 10}


def js(code):
    pre = (f"global.LiveCore = require({json.dumps(str(WEB / 'livecore.js'))}); const P = require({json.dumps(str(WEB / 'payoff.js'))});"
           f"const ctx = {json.dumps(CTX)};\n")
    r = subprocess.run([NODE, "-e", pre + code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_long_call_bounds_breakeven_and_expiry_payoff():
    a = js("const a = P.analyse([{right:'CE', K:25000, lots:1}], ctx); console.log(JSON.stringify({prem: a.legs[0].entry, net: a.net, be: a.be, maxP: a.maxProfit === Infinity, maxL: a.maxLoss, "
           "exp: P.pnl(a.legs, ctx, 26000, 30), pop: a.pop, delta: a.delta}))")
    assert abs(a["net"] - a["prem"] * 65) < 1e-6 and a["maxP"] and abs(a["maxL"] + a["net"]) < 1e-6        # the most a long call loses is its premium
    assert len(a["be"]) == 1 and abs(a["be"][0] - (25000 + a["prem"])) < 2                                    # break-even = strike + premium
    assert abs(a["exp"] - (65 * (1000 - a["prem"]))) < 1e-6                                                 # at 26,000 on expiry
    assert 0.3 < a["pop"] < 0.45 and 0.5 * 65 < a["delta"] < 0.6 * 65                                         # ~0.5 delta a unit, times the lot


def test_short_straddle_is_unbounded_and_profits_between_its_break_evens():
    a = js("const a = P.analyse(P.preset('short_straddle', ctx, [24000,24500,25000,25500,26000]), ctx); "
           "console.log(JSON.stringify({be: a.be, maxL: a.maxLoss === -Infinity, maxP: a.maxProfit, net: a.net, theta: a.theta, vega: a.vega, gamma: a.gamma}))")
    assert a["maxL"] and abs(a["maxP"] + a["net"]) < 50 and a["net"] < 0                                     # credit received; the most made is about the credit
    assert len(a["be"]) == 2 and a["be"][0] < 25000 < a["be"][1]
    assert a["theta"] > 0 and a["vega"] < 0 and a["gamma"] < 0                                              # earns from time, loses from vol and from movement


def test_iron_condor_is_bounded_on_both_sides():
    a = js("const ks=[]; for (let k=23000;k<=27000;k+=100) ks.push(k); const a = P.analyse(P.preset('iron_condor', ctx, ks), ctx); "
           "console.log(JSON.stringify({maxP: a.maxProfit, maxL: a.maxLoss, n: a.legs.length, strikes: a.legs.map(l=>l.K)}))")
    assert a["n"] == 4 and a["strikes"] == sorted(a["strikes"])
    assert a["maxP"] > 0 and a["maxL"] < 0 and abs(a["maxL"]) < 1e9                                         # both finite


def test_smile_interpolation_and_flat_wings():
    a = js("console.log(JSON.stringify([P.smileIv(ctx.smile, 24000), P.smileIv(ctx.smile, 20000), P.smileIv(ctx.smile, 30000), P.smileIv([], 25000)]))")
    assert abs(a[0] - 0.175) < 1e-12 and a[1] == 0.20 and a[2] == 0.14 and a[3] is None


def test_put_call_parity_holds_through_the_analyser():
    a = js("const c = P.analyse([{right:'CE',K:25500,lots:1},{right:'PE',K:25500,lots:-1}], ctx), f = P.analyse([{right:'FUT',K:0,lots:1}], ctx);"
           "console.log(JSON.stringify([P.pnl(c.legs, ctx, 26200, 30), P.pnl(f.legs, ctx, 26200, 30), c.net]))")
    # a long call and a short put at one strike behave like a future, less the strike's discounted distance: the payoff at expiry differs by a constant
    assert abs((a[0] - a[1]) - (65 * (25000 - 25500) - a[2])) < 1e-6
