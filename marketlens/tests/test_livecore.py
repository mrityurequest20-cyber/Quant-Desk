

def test_mcx_closes_at_2355_while_the_us_is_off_daylight_saving_and_2330_otherwise():
    import json, subprocess
    from pathlib import Path
    js = Path(__file__).resolve().parents[1] / "web" / "livecore.js"
    out = subprocess.run(["node", "-e", f"const L=require({json.dumps(str(js))}); console.log(JSON.stringify(['2026-11-30T18:00:00Z','2026-07-01T18:00:00Z','2026-03-07T18:00:00Z','2026-03-09T18:00:00Z','2026-11-02T05:00:00Z'].map((d) => L.mcxCloseHHMM(Date.parse(d)))))"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == ["23:55", "23:30", "23:55", "23:30", "23:55"]


def test_the_live_trading_clock_matches_the_end_of_day_one():
    """A live front IV is restated on the trading clock exactly as the history (engine/vol.py) is, so the live
    percentile against iv_front compares like with like: Friday close to Tuesday's expiry is 4 calendar days but 2.4
    trading units, Monday to next Tuesday 8 days and 6.4 units."""
    import json, subprocess
    from pathlib import Path
    import numpy as np
    import pandas as pd
    from marketlens.engine import vol as V
    js = Path(__file__).resolve().parents[1] / "web" / "livecore.js"
    pairs = [("2026-11-27", "2026-12-01"), ("2026-11-30", "2026-12-08"), ("2026-11-02", "2026-12-02"), ("2026-11-28", "2026-12-01")]
    code = (f"const L=require({json.dumps(str(js))}); const at=(s)=>Date.parse(s+'T15:30:00+05:30');"
            f"console.log(JSON.stringify({json.dumps(pairs)}.map(([a,b])=>[L.clockDays(at(a),b), L.tradingIV(0.12,at(a),b)])))")
    got = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    for (a, b), (days, iv) in zip(pairs, got):
        assert abs(days[1] - float(V.busy_days(pd.Timestamp(a), pd.Timestamp(b))[0])) < 1e-9
        assert abs(iv - float(V.trading_iv([0.12], [pd.Timestamp(a)], [pd.Timestamp(b)])[0])) < 1e-9
    assert got[0][0] == [4, 2.4] and got[1][0] == [8, 6.4]
    assert abs(got[0][1] / 0.12 - 1.1344) < 1e-3 and abs(got[2][1] / 0.12 - 1) < 0.03     # the short end moves, a month barely


def test_the_cost_to_act_is_the_straddles_two_sided_spread_and_only_from_real_quotes():
    """Buying the at-the-money straddle at the ask and selling at the bid: the two legs' spreads over the straddle's
    mid. A leg without a two-sided quote gives no cost, never a guessed one."""
    import json, subprocess
    from pathlib import Path
    js = Path(__file__).resolve().parents[1] / "web" / "livecore.js"
    rows = [{"K": 100, "right": "CE", "ltp": 5.0, "vol": 10, "oi": 1, "bid": 4.8, "ask": 5.2},
            {"K": 100, "right": "PE", "ltp": 5.0, "vol": 10, "oi": 1, "bid": 4.9, "ask": 5.1}]
    code = (f"const L=require({json.dumps(str(js))}); const r={json.dumps(rows)};"
            f"const a=L.readExpiry(r, 7/365); r[1].bid=0; const b=L.readExpiry(r, 7/365); console.log(JSON.stringify([a.cost, b.cost||null]))")
    a, b = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    assert abs(a["round_trip"] - 0.6 / 10.0) < 1e-9 and abs(a["one_way"] - 0.03) < 1e-9 and abs(a["spread_pts"] - 0.6) < 1e-9
    assert b is None


def test_the_live_front_is_the_close_of_day_front_two_calendar_days_out():
    """On Monday 30 Nov 2026 the Tuesday weekly (1 day) is not the front, as at Monday's close vol.front would skip it;
    on the Friday before it was (4 days). Unreadable expiries are passed over either way."""
    import json, subprocess
    from pathlib import Path
    js = Path(__file__).resolve().parents[1] / "web" / "livecore.js"
    r = {"expiries": [{"expiry": "2026-12-01", "ok": True}, {"expiry": "2026-12-03", "ok": False}, {"expiry": "2026-12-08", "ok": True}]}
    code = (f"const L=require({json.dumps(str(js))}); const r={json.dumps(r)};"
            "const at=(s)=>Date.parse(s+'+05:30');"
            "console.log(JSON.stringify([L.frontExpiry(r, at('2026-11-30T10:00:00')).expiry, L.frontExpiry(r, at('2026-11-27T15:00:00')).expiry,"
            " L.frontExpiry(r, at('2026-11-29T23:30:00')).expiry, L.frontExpiry({expiries: []}, 0)]))")
    out = json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)
    assert out == ["2026-12-08", "2026-12-01", "2026-12-01", None]          # Sunday night: Tuesday is still two days out


def test_a_blank_or_impossible_quote_never_stops_the_live_read():
    """Stress test, 6 Dec 2026: one null entry in the relay's quotes threw and stopped every live panel, and an
    infinite price passed as fresh."""
    import json, subprocess
    from pathlib import Path
    js = Path(__file__).resolve().parents[1] / "web" / "livecore.js"
    q = {"NIFTY": None, "NIFTY-FUT": "x", "NIFTY08DEC2625900PE": None, "NIFTY08DEC2625900CE": None, "NIFTY08DEC2625700CE": {}, "NIFTY08DEC2625700PE": {"ltp": None, "age_s": 1}}
    code = (f"const L=require({json.dumps(str(js))}); const q={json.dumps(q)}; q['NIFTY08DEC2625800CE']={{ltp:Infinity,age_s:1}};"
            "const now=Date.parse('2026-12-07T06:00:00Z'); const r=L.readUnderlying(q,'NIFTY',{nowMs:now,maxAge:120});"
            "const q2={NIFTY:{ltp:Infinity,age_s:1}}; const r2=L.readUnderlying(q2,'NIFTY',{nowMs:now,maxAge:120});"
            "L.positioning(q,'NIFTY',now); L.futuresMonths(q,'NIFTY',{nowMs:now,maxAge:120},[],25700);"
            "console.log(JSON.stringify([r.spot ?? null, r2.spot ?? null]))")
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [None, None]
