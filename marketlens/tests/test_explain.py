"""The "Explain" reading on each chart (web/explain.js): written from the chart's own numbers, so it must follow them."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")


def run(id_, option, ctx=None):
    js = (f"const E = require({json.dumps(str(WEB / 'explain.js'))});"
          f"console.log(JSON.stringify(E.explain({json.dumps(id_)}, {json.dumps(option)}, {json.dumps(ctx or {})})));")
    out = subprocess.run([NODE, "-e", js], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def now(id_, option, ctx=None):
    return run(id_, option, ctx)["now"]


def days(n):
    import datetime as dt
    d0 = dt.date(2026, 1, 1)
    return [str(d0 + dt.timedelta(days=i)) for i in range(n)]


def test_vix_reads_the_last_value_its_rank_and_the_daily_move():
    xs = days(30)
    v = [12 + i * 0.1 for i in range(29)] + [20.0]
    lines = now("vix", {"xAxis": [{"type": "category", "data": xs}], "series": [{"type": "line", "data": v}]})
    assert lines[0].startswith("India VIX is 20.0 on 30 Jan 2026: very high") and "1.25% a day" in lines[1]
    assert "Highest in this period: 20.0 on 30 Jan 2026" in lines[3]


def test_the_reading_follows_the_period_on_screen():
    xs = days(30)
    v = [30.0] * 10 + [10.0] * 19 + [15.0]
    full = now("vix", {"xAxis": [{"type": "category", "data": xs}], "series": [{"type": "line", "data": v}]})
    zoom = now("vix", {"xAxis": [{"type": "category", "data": xs}], "dataZoom": [{"startValue": 10, "endValue": 29}],
                       "series": [{"type": "line", "data": v}]})
    assert "Highest in this period: 30.0" in full[-1] and "Highest in this period: 15.0" in zoom[-1]


def test_iv_against_realised_says_which_is_dearer():
    xs = days(5)
    o = {"xAxis": [{"type": "category", "data": xs}], "series": [
        {"name": "Implied 30d", "data": [0.15, 0.15, 0.15, 0.15, 0.14]}, {"name": "Realised 21d", "data": [0.12, 0.12, 0.12, 0.12, 0.166]}]}
    r = run("ivrv", o)
    assert "14.0%" in r["now"][0] and "16.6%" in r["now"][0] and "dearer than movement on 80% of days" in r["now"][1]
    assert "cheaper than the movement the market has actually delivered" in r["means"][0] and r["watch"]


def test_oi_names_the_walls_and_where_the_price_sits():
    ks = ["25,000", "25,500", "26,000", "27,000"]
    o = {"yAxis": [{"type": "category", "data": ks}], "xAxis": [{"type": "value"}], "series": [
        {"name": "Calls", "type": "bar", "data": [1, 5, 8, 20], "markLine": {"data": [{"yAxis": 1}]}},
        {"name": "Puts", "type": "bar", "data": [-30, -10, -2, 0]}]}
    r = run("oi", o)
    assert "Biggest pile of calls: 27,000" in r["now"][0] and "puts: 25,000" in r["now"][0]
    assert "sits between the walls" in r["means"][0]
    assert "Since the last close" in now("oi", o, {"view": "Today's change"})[0]


def test_gamma_profile_reads_the_sign_at_the_price_and_the_flip():
    o = {"series": [{"type": "line", "data": [[25000, 6000], [25600, 4000], [26000, 500], [26100, -300], [26800, -1800]],
                     "markLine": {"data": [{"yAxis": 0}, {"xAxis": 25607.2}, {"xAxis": 26066.4}]}}]}
    r = run("gprof", o)
    assert "hedgers' net gamma is positive" in r["now"][0] and "26,066" in r["now"][1]
    assert "range-bound" in r["means"][0] and "26,066" in r["watch"][0]


def test_term_structure_shape():
    o = {"series": [{"name": "Today", "data": [{"value": [4, 0.18], "name": "a"}, {"value": [30, 0.15], "name": "b"}, {"value": [88, 0.14], "name": "c"}]}]}
    r = run("term", o)
    assert "inverted" in r["now"][0] and "Inverted" in r["means"][0]


def test_flows_totals_and_streak():
    xs = days(4)
    o = {"xAxis": [{"type": "category", "data": xs}], "series": [{"name": "FII", "data": [100, -50, -60, -70]}, {"name": "DII", "data": [10, 20, 30, 40]}]}
    lines = now("fd", o)
    assert "FIIs sold ₹70 cr and DIIs bought ₹40 cr" in lines[0] and "net sold ₹80 cr" in lines[1] and "last 3 sessions in a row" in lines[2]


def test_any_other_chart_gets_a_generic_reading_and_bad_input_never_throws():
    xs = days(3)
    lines = now("somethingNew", {"xAxis": [{"type": "category", "data": xs}], "series": [{"name": "X", "type": "line", "data": [1, 2, 3]}]})
    assert lines[0].startswith("X: ") and "Period: 1 Jan 2026 to 3 Jan 2026." in lines[-1]
    assert run("vix", {"series": []}) == {"now": [], "means": [], "watch": []} and run("oi", {})["now"] == []


def test_live_charts_read_their_own_minute_data():
    mins = ["09:15", "09:16", "11:30", "13:05"]
    r = run("liveIntra", {"xAxis": [{"type": "category", "data": mins}], "series": [
        {"name": "Straddle", "data": [400, 390, 360, 340]}, {"name": "Implied vol", "data": [0.14, 0.141, 0.15, 0.16]}]})
    assert "At 13:05 the at-the-money straddle costs ₹340.0, against ₹400.0 at 09:15 (−15% today)" in r["now"][0]
    assert "16.0% now" in r["now"][1] and "has risen today" in r["means"][1]
    t = run("liveTerm", {"series": [{"name": "Now", "data": [{"value": [3, 0.13]}, {"value": [30, 0.14]}]},
                                    {"name": "Last close", "data": [{"value": [3, 0.12]}, {"value": [30, 0.13]}]}]})
    assert "rising" in t["now"][0] and "Against the last close, options overall are dearer by about 1.0 pts" in t["now"][1]
    add = run("liveOi", {"yAxis": [{"type": "category", "data": ["25,000", "25,500", "26,000"]}], "series": [
        {"name": "Calls added", "data": [10, 50, 900]}, {"name": "Puts added", "data": [800, 20, -30]}]})
    assert "the most calls were added at 26,000" in add["now"][0] and "the most puts added at 25,000" in add["now"][0]


def test_news_coverage_reads_counts_and_says_so_when_there_are_none():
    xs = [f"2026-{m:02d}-01" for m in range(1, 13)]
    lines = now("nwk", {"xAxis": [{"type": "category", "data": xs}], "series": [{"type": "bar", "data": [0, 1, 2, 2, 0, 1, 2, 3, 2, 1, 2, 14]}]})
    assert "has 14 stories, against 2 the week before; a typical week this year had 2" in lines[0] and "2 of 12 weeks had none" in lines[1]
    assert now("nwk", {"xAxis": [{"type": "category", "data": xs}], "series": [{"type": "bar", "data": [0] * 12}]}) == ["No stories about this situation in the past year."]


def test_term_structure_with_one_or_no_expiry_says_why_there_is_no_curve():
    one = now("term", {"series": [{"name": "Today", "data": [[33, 0.188]]}]})
    assert one[0].startswith("Only one expiry is listed here (33 days), priced at 18.8%")
    assert now("term", {"series": [{"name": "Today", "data": []}]})[0].startswith("No expiry had usable option prices")


def test_a_narrow_smile_is_reported_as_too_narrow_not_left_blank():
    pts = [[-0.02, 0.21], [-0.01, 0.2], [0.0, 0.19], [0.01, 0.2], [0.02, 0.21]]
    lines = now("smile", {"series": [{"name": "2026-12-29", "data": pts}]})
    assert "At the price IV is 19.0%" in lines[0] and "too narrow" in lines[0]


def test_callouts_flow_as_text_not_as_a_flex_row():
    css = (WEB / "style.css").read_text()
    rule = css[css.index(".callout {"):].split("}")[0]
    assert "display: flex" not in rule                                     # a flex callout lays every word run side by side
