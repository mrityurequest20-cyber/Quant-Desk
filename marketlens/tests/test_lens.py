"""The Lens (web/lens.js): the range options price to each expiry, and the odds under it, drawn from data/sym/*.json."""
import json
import subprocess
from pathlib import Path

LENS = Path(__file__).resolve().parents[1] / "web" / "lens.js"


def run(expr, d):
    js = f"const L = require({json.dumps(str(LENS))}); const d = {json.dumps(d)}; console.log(JSON.stringify({expr}));"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def sym(n=45, **over):
    dates = [f"2026-{10 + (i // 28):02d}-{1 + i % 28:02d}" for i in range(n)]
    d = {"meta": {"symbol": "NIFTY", "name": "Nifty 50"},
         "series": {"d": dates, "close": [25000 + 10 * i for i in range(n)]},
         "term": {"now": [
             {"expiry": "2026-12-08", "days": 4, "straddle": 276.1, "F": 25768.51, "series": "weekly", "iv": 0.128},
             {"expiry": "2026-12-15", "days": 11, "straddle": 501.35, "F": 25798.35, "series": "weekly", "iv": 0.141},
             {"expiry": "2026-12-29", "days": 25, "straddle": 736.45, "F": 25852.76, "series": "current month", "iv": 0.137},
             {"expiry": "2027-01-25", "days": 52, "straddle": 1071.75, "F": 26018.72, "series": "near month", "iv": 0.138},
             {"expiry": "2027-02-23", "days": 81, "straddle": 1362.4, "F": 26134.17, "series": "far month", "iv": 0.140}]},
         "scorecard": {"inside_all": 0.6002, "n": 1961, "since": "2019-01-01"}}
    d["series"]["d"][-1] = "2026-12-04"
    d.update(over)
    return d


def test_ranges_are_the_futures_price_plus_and_minus_the_straddle():
    m = run("L.build(d)", sym())
    assert [r["expiry"] for r in m["ranges"]] == ["2026-12-08", "2026-12-15", "2026-12-29"]   # the next 40 days, 3 at most
    r = m["ranges"][0]
    assert abs(r["lo"] - 25492.41) < 0.01 and abs(r["hi"] - 26044.61) < 0.01
    assert abs(r["move"] - 276.1 / 25768.51) < 1e-12
    assert len(m["hist"]) == 30 and m["hist"][-1]["d"] == "2026-12-04"


def test_the_headline_says_the_range_in_numbers():
    h = run("L.headline(L.build(d))", sym())
    assert h["h1"] == "Options price NIFTY to move about ±1.1% by Tue 8 Dec."
    assert "25,492 to 26,045" in h["lead"]


def test_odds_are_ten_dots_and_say_the_share_that_held():
    html = run("L.oddsHtml(L.build(d))", sym())
    assert html.count('<i class="on">') == 6 and html.count("<i ") == 10
    assert "Held 6 times in 10." in html and "60% of the time" in html and "about 4 times in 10" in html
    assert "counting every horizon" in html          # no buckets: the all-horizon rate, said to be one


def test_odds_use_the_bucket_for_the_next_expirys_days_to_go():
    b = [{"bucket": "1-3 days", "n": 1021, "inside": 0.42}, {"bucket": "4-8 days", "n": 917, "inside": 0.81},
         {"bucket": "9-20 days", "n": 40, "inside": 0.9}]
    d = sym()
    d["scorecard"]["buckets"] = b
    m = run("L.build(d)", d)                          # next expiry is 4 days out
    assert m["held"] == 0.81 and m["heldN"] == 917 and m["heldHorizon"] == "4–8 days"
    html = run("L.oddsHtml(L.build(d))", d)
    assert "Held 8 times in 10." in html and ", 4–8 days before expiry, 81% of the time" in html
    d["term"]["now"] = d["term"]["now"][1:]           # next expiry 11 days out: its bucket has too few cases
    m = run("L.build(d)", d)
    assert m["held"] == 0.6002 and m["heldHorizon"] is None and m["heldN"] == 1961


def test_no_odds_without_a_scorecard_and_no_lens_without_prices():
    assert run("L.oddsHtml(L.build(d))", sym(scorecard={})) == ""
    assert run("L.build(d)", sym(term={"now": []})) is None
    assert run("L.build(d)", sym(n=3)) is None


def test_only_expiries_after_the_last_close_and_a_far_one_when_nothing_is_near():
    d = sym()
    d["term"]["now"] = [{"expiry": "2026-12-04", "days": 0, "straddle": 10, "F": 25000},
                        {"expiry": "2027-01-25", "days": 52, "straddle": 1071.75, "F": 26018.72}]
    m = run("L.build(d)", d)
    assert [r["expiry"] for r in m["ranges"]] == ["2027-01-25"]


def test_the_drawing_has_no_broken_numbers_at_desktop_or_phone_width():
    for w, compact in ((1000, False), (340, True)):
        s = run(f"L.svg(L.build(d), {{ width: {w}, height: 300, compact: {json.dumps(compact)} }})", sym())
        assert "NaN" not in s and "undefined" not in s and "Infinity" not in s
        assert s.count(">±2.8%<") == 1                      # the furthest band always carries its label
    assert ">±1.1%<" not in run("L.svg(L.build(d), { width: 340, height: 230, compact: true })", sym())   # no room for it on a phone


def test_axis_ticks_are_round_numbers():
    assert run("L.ticks(22000, 26500)", {}) == [22000, 23000, 24000, 25000, 26000]


def test_day_bands_measure_the_move_in_priced_days_and_flag_twice():
    k = run("L.dayRead({ chg: 0.01332, iv: 0.16305 })", {})
    assert abs(k["day"] - 0.16305 / 252 ** 0.5) < 1e-12 and abs(k["ratio"] - 1.297) < 0.01
    html = run("L.dayBandsHtml([{ symbol: 'BANKNIFTY', chg: 0.01332, iv: 0.16305 }, { symbol: 'DIXON', chg: -0.0314, iv: 0.21 },"
               " { symbol: 'NOIV', chg: 0.01, iv: null }])", {})
    assert "BANKNIFTY" in html and "1.3×" in html and "NOIV" not in html
    assert html.count('dband-r hot') == 1 and "−3.14%" in html     # 3.14% against a 1.32% priced day: past the alert line
    assert run("L.dayBandsHtml([])", {}) == ""
