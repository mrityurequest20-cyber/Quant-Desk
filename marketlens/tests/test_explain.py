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


def days(n):
    import datetime as dt
    d0 = dt.date(2026, 1, 1)
    return [str(d0 + dt.timedelta(days=i)) for i in range(n)]


def test_vix_reads_the_last_value_its_rank_and_the_daily_move():
    xs = days(30)
    v = [12 + i * 0.1 for i in range(29)] + [20.0]
    lines = run("vix", {"xAxis": [{"type": "category", "data": xs}], "series": [{"type": "line", "data": v}]})
    assert lines[0].startswith("India VIX is 20.0 on 30 Jan 2026: very high") and "1.25% a day" in lines[1]
    assert "Highest in this period: 20.0 on 30 Jan 2026" in lines[2]


def test_the_reading_follows_the_period_on_screen():
    xs = days(30)
    v = [30.0] * 10 + [10.0] * 19 + [15.0]
    full = run("vix", {"xAxis": [{"type": "category", "data": xs}], "series": [{"type": "line", "data": v}]})
    zoom = run("vix", {"xAxis": [{"type": "category", "data": xs}], "dataZoom": [{"startValue": 10, "endValue": 29}],
                       "series": [{"type": "line", "data": v}]})
    assert "Highest in this period: 30.0" in full[2] and "Highest in this period: 15.0" in zoom[2]


def test_iv_against_realised_says_which_is_dearer():
    xs = days(5)
    o = {"xAxis": [{"type": "category", "data": xs}], "series": [
        {"name": "Implied 30d", "data": [0.15, 0.15, 0.15, 0.15, 0.14]}, {"name": "Realised 21d", "data": [0.12, 0.12, 0.12, 0.12, 0.166]}]}
    lines = run("ivrv", o)
    assert "14.0%" in lines[0] and "16.6%" in lines[0] and "cheaper than recent movement" in lines[1]
    assert "dearer than movement on 80% of days" in lines[2]


def test_oi_names_the_walls_and_where_the_price_sits():
    ks = ["25,000", "25,500", "26,000", "27,000"]
    o = {"yAxis": [{"type": "category", "data": ks}], "xAxis": [{"type": "value"}], "series": [
        {"name": "Calls", "type": "bar", "data": [1, 5, 8, 20], "markLine": {"data": [{"yAxis": 1}]}},
        {"name": "Puts", "type": "bar", "data": [-30, -10, -2, 0]}]}
    lines = run("oi", o)
    assert "Biggest pile of calls: 27,000" in lines[0] and "puts: 25,000" in lines[0]
    assert "sits between the two walls" in lines[1]
    assert "Today's change" in run("oi", o, {"view": "Today's change"})[0]


def test_gamma_profile_reads_the_sign_at_the_price_and_the_flip():
    o = {"series": [{"type": "line", "data": [[25000, 6000], [25600, 4000], [26000, 500], [26100, -300], [26800, -1800]],
                     "markLine": {"data": [{"yAxis": 0}, {"xAxis": 25607.2}, {"xAxis": 26066.4}]}}]}
    lines = run("gprof", o)
    assert "hedgers' net gamma is positive" in lines[0] and "calms moves" in lines[0] and "26,066" in lines[1]


def test_term_structure_shape():
    o = {"series": [{"name": "Today", "data": [{"value": [4, 0.18], "name": "a"}, {"value": [30, 0.15], "name": "b"}, {"value": [88, 0.14], "name": "c"}]}]}
    assert "inverted" in run("term", o)[1]


def test_flows_totals_and_streak():
    xs = days(4)
    o = {"xAxis": [{"type": "category", "data": xs}], "series": [{"name": "FII", "data": [100, -50, -60, -70]}, {"name": "DII", "data": [10, 20, 30, 40]}]}
    lines = run("fd", o)
    assert "FIIs sold ₹70 cr and DIIs bought ₹40 cr" in lines[0] and "net sold ₹80 cr" in lines[1] and "last 3 sessions in a row" in lines[2]


def test_any_other_chart_gets_a_generic_reading_and_bad_input_never_throws():
    xs = days(3)
    lines = run("somethingNew", {"xAxis": [{"type": "category", "data": xs}], "series": [{"name": "X", "type": "line", "data": [1, 2, 3]}]})
    assert lines[0].startswith("X: ") and "Period: 1 Jan 2026 to 3 Jan 2026." in lines[-1]
    assert run("vix", {"series": []}) == [] and run("oi", {}) == []
