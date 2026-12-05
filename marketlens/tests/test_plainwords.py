"""Plain words in Simple mode (web/plainwords.js): the jargon goes, the numbers stay, and running it twice changes nothing."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "web"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

CASES = {
    "IV 13.7 (63% of the past year)": "options' price higher than 63% of the past year",
    "Options price (IV 30d)": "Options' price (next month)",
    "30-day IV: 13.8 → 13.7 (-0.1 vol pts, 0.0σ for it)": "1-month expected swing: 13.8 → 13.7 (-0.1 pts, 0.0× its typical change)",
    "a 2.1-sigma day for BHEL": "a 2.1× normal-size day for BHEL",
    "Long build-up in NIFTY futures": "New buying in NIFTY futures",
    "Short covering": "Sellers exiting",
    "PCR 1.2, max pain 24500": "put/call ratio 1.2, sellers' best price 24500",
    "FII cash: last 5 sessions": "Foreign investors' cash: last 5 sessions",
    "Realised 21d (actual)": "What actually happened (1 month)",
    "A fairly priced straddle gives about 57%": "Fairly priced options give about 57%",
    "92nd percentile of 1y": "higher than 92% of the past year",
    "Term structure": "Near vs far months",
}
UNTOUCHED = ["Long straddle", "Short straddle", "NIFTY closed at 24,512", "RBI holds rates"]


def plain(texts):
    js = (f"const P = require({json.dumps(str(WEB / 'plainwords.js'))});"
          f"console.log(JSON.stringify({json.dumps(texts)}.map(t => [P.plain(t), P.plain(P.plain(t))])));")
    return json.loads(subprocess.run([NODE, "-e", js], capture_output=True, text=True, check=True).stdout)


def test_jargon_becomes_plain_words_and_numbers_stay():
    got = plain(list(CASES))
    for (src, want), (once, _) in zip(CASES.items(), got):
        assert once == want, src


def test_running_twice_changes_nothing():
    for once, twice in plain(list(CASES) + UNTOUCHED):
        assert once == twice


def test_strategy_names_and_plain_sentences_are_left_alone():
    for src, (once, _) in zip(UNTOUCHED, plain(UNTOUCHED)):
        assert once == src
