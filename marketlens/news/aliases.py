"""News: which of the universe's instruments a story names, by lookup (the student's first read of the targets).

A model guessing "which stock is this about" from word statistics misses names it saw rarely and confuses look-alikes;
a table of the names each instrument goes by in Indian news does not. The table is deliberately strict where a name is
shared: "Kotak Mahindra" is the bank, not Mahindra & Mahindra; "Reliance Power" is not Reliance Industries; "BSE Sensex"
is the index, not BSE Ltd; "HDFC Life" is not HDFC Bank. What a hit MEANS (is the story about it, or does it only
mention it?) is left to the student: a hit is a strong hint it learns to weigh, not a label.

Pure: tested in marketlens/tests/test_news_aliases.py.
"""
from __future__ import annotations

import re

# symbol -> patterns (case-insensitive unless the pattern sets (?-i)); \b-bounded; negative look-aheads keep the
# namesakes out
ALIASES: dict[str, list[str]] = {
    # ---- indices ----
    "NIFTY": [r"(?<!bank\s)(?<!fin\s)nifty(?:\s*50)?(?!\s*(?:bank|fin|financial|next|midcap|mid\s*cap|it\b|pharma|auto|metal|fmcg|realty|psu|media|energy|smallcap|small\s*cap|private|pvt|oil|healthcare|consumer|infra|commodit|cpse|mnc|services|serv))",
              r"nse\s+(?:benchmark|index)", r"benchmark\s+indices"],
    "BANKNIFTY": [r"bank\s*nifty", r"nifty\s*bank"],
    "FINNIFTY": [r"fin\s*nifty", r"nifty\s*fin(?:ancial)?(?:\s*services)?"],
    "MIDCPNIFTY": [r"midcp\s*nifty", r"nifty\s*mid\s*cap\s*select", r"midcap\s*select"],
    "NIFTYNXT50": [r"nifty\s*next\s*50", r"niftynxt50", r"nifty\s*junior"],
    "SENSEX": [r"sensex", r"bse\s*30"],
    "BANKEX": [r"bankex"],
    "INDIAVIX": [r"india\s*vix", r"(?-i:VIX)"],
    # ---- stocks ----
    "RELIANCE": [r"reliance(?:\s+industries)?(?!\s*(?:power|capital|infra|infrastructure|communications|home|naval|nippon|general|retail\s+ventures\s+fund|mutual))",
                 r"(?-i:RIL)", r"jio(?:\s*platforms)?", r"mukesh\s+ambani"],
    "HDFCBANK": [r"hdfc\s*bank", r"hdfcbank"],
    "SBIN": [r"state\s+bank\s+of\s+india", r"(?-i:SBI)(?!\s*(?:card|cards|life|general|mutual|mf|funds?|caps|capital))", r"sbin"],
    "ICICIBANK": [r"icici\s*bank", r"icicibank"],
    "TCS": [r"(?-i:TCS)", r"tata\s+consultancy(?:\s+services)?"],
    "BHARTIARTL": [r"bharti\s+airtel", r"airtel", r"bhartiartl"],
    "BSE": [r"bse\s+(?:ltd|limited|shares?|stock|share\s+price)", r"(?-i:BSE)(?=\s+(?:q[1-4]|results?|profit|revenue|net))"],
    "INFY": [r"infosys", r"(?-i:INFY|Infy)"],
    "AXISBANK": [r"axis\s*bank", r"axisbank"],
    "MARUTI": [r"maruti(?:\s+suzuki)?"],
    "DIXON": [r"dixon(?:\s+technologies)?"],
    "PAYTM": [r"paytm", r"one\s*97(?:\s+communications)?"],
    "BAJAJ-AUTO": [r"bajaj\s+auto"],
    "KOTAKBANK": [r"kotak(?:\s+mahindra)?(?:\s+bank)?(?!\s*(?:mutual|mf|securities|life|amc|alternate|asset))", r"kotakbank"],
    "BHEL": [r"bhel", r"bharat\s+heavy\s+electricals"],
    "LAURUSLABS": [r"laurus(?:\s+labs)?"],
    "DIVISLAB": [r"divi'?s(?:\s+lab(?:oratorie)?s)?", r"divislab"],
    "ITC": [r"(?-i:ITC)(?!\s*(?:hotels?|infotech))"],
    "BAJFINANCE": [r"bajaj\s+finance", r"bajfinance"],
    "M&M": [r"(?<!kotak\s)mahindra\s*(?:&|and)\s*mahindra", r"(?-i:M&M)", r"(?<!kotak\s)(?<!tech\s)mahindra(?!\s*(?:&|and|finance|lifespace|logistics|holidays|cie|epc|first|tech))"],
}

_COMPILED = {s: [re.compile(r"(?i)(?<![\w&])" + p + r"(?![\w&])") for p in ps] for s, ps in ALIASES.items()}


def hits(text: str) -> list[str]:
    """The instruments a text names, in the order the table lists them."""
    t = text or ""
    return [s for s, ps in _COMPILED.items() if any(p.search(t) for p in ps)]


def hint(text: str) -> str:
    """The hits as a short phrase the student reads with the story ("names: INFY, TCS"), or "" when there are none."""
    h = hits(text)
    return ("names: " + ", ".join(h)) if h else ""
