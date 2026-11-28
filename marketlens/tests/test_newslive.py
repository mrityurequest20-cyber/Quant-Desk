"""Live headlines on the News page (web/newslive.js): the desk's digest matched to the running situations with the same
patterns the daily build uses (news/situations.py), so the browser and Python can never disagree on what belongs where."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from marketlens.news import situations as NS

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

SITS = [{"id": sid.split(":", 1)[1].lower(), "name": s["name"], "re": s["re"]} for sid, s in NS.SITUATIONS.items()]


def summarize(digest, now_ms):
    js = (f"const N = require({json.dumps(str(WEB / 'newslive.js'))});"
          f"console.log(JSON.stringify(N.summarize({json.dumps(digest)}, {json.dumps(SITS)}, {now_ms})));")
    return json.loads(subprocess.run([NODE, "-e", js], capture_output=True, text=True, check=True).stdout)


def test_every_situation_pattern_compiles_in_the_browser_and_matches_like_python():
    titles = ["Iran threatens to close Strait of Hormuz", "OPEC+ agrees deeper output cut", "Houthi attack on Red Sea shipping",
              "RBI keeps repo rate unchanged", "Fed holds rates, Powell signals patience", "Sensex closes flat", "Brent crude surges past $100"]
    digest = {"items": [{"title": t, "ts": f"2026-11-27T0{i}:00:00Z", "tone": 0, "impact": "low"} for i, t in enumerate(titles)]}
    out = summarize(digest, 1795000000000)
    js = {r["title"]: sorted(r["sits"]) for r in out["rows"]}
    for t in titles:
        py = sorted(sid.split(":", 1)[1].lower() for sid, s in NS.SITUATIONS.items()
                    if re.search(re.sub(r"\((?!\?)", "(?:", s["re"]), t, flags=re.I))
        assert js[t] == py, t
    assert js["Sensex closes flat"] == [] and "iran_us_israel" in js["Iran threatens to close Strait of Hormuz"]


def test_newest_first_today_counts_and_latest_per_situation():
    now = 1795876200000                      # 2026-11-28 13:30 IST
    digest = {"items": [
        {"title": "Iran says talks are over", "ts": "2026-11-28T06:00:00Z", "tone": -0.6, "impact": "high"},
        {"title": "Iran nuclear site struck", "ts": "2026-11-28T07:30:00Z", "tone": -0.8, "impact": "high"},
        {"title": "Iran and US to resume talks", "ts": "2026-11-27T10:00:00Z", "tone": 0.4, "impact": "medium"},
        {"title": "OPEC meets next week", "ts": "2026-11-28T05:00:00Z", "tone": 0, "impact": "low"}],
        "events": [{"type": "geopolitics", "level": "high"}]}
    out = summarize(digest, now)
    assert [r["title"] for r in out["rows"]][:2] == ["Iran nuclear site struck", "Iran says talks are over"]
    b = out["bySit"]["iran_us_israel"]
    assert (b["n"], b["today"], b["latest"]["title"]) == (3, 2, "Iran nuclear site struck")
    assert out["bySit"]["opec"]["today"] == 1 and out["events"][0]["type"] == "geopolitics"


def test_an_empty_or_odd_digest_never_throws():
    assert summarize(None, 0) == {"rows": [], "bySit": {}, "events": []}
    assert summarize({"items": [{"no": "title"}, None]}, 0)["rows"] == []
