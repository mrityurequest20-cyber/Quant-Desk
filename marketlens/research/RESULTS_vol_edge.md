# Results: sharper odds and a second opinion on volatility

Run 6 Dec 2026 on the warehouse to 5 Dec 2026, against the bars in `SPEC_vol_edge.md` (committed before the first
run). Fit on 2019–2023, test on 2024 to date. Reproduce with
`python -m marketlens.research.vol_edge --warehouse <folder> --out <folder>`.

## Verdict: both fail. Nothing changes on screen.

| | Bar | Indices | Stocks |
|---|---|---|---|
| **A. Conditional odds**: Brier skill vs the Lens's own rate | ≥ 1%, 90% low end > 0, slope 0.7–1.3 | **−0.6%** [−1.8%, +0.5%], slope 0.05 | **−0.05%** [−1.0%, +0.9%], slope 0.10 |
| **B. HAR + IV vs IV alone**: QLIKE gain | ≥ 3%, Newey-West t ≥ 2 | +2.1%, t = 0.24 | +0.3%, t = 0.23 |
| HAR alone vs IV alone | (reported) | **−11%** (worse) | **−11%** (worse) |

Test sizes: A, 2,594 index days (about 350 expiries) and 12,913 stock days (630 expiries). B, 2,611 and 12,697 days.

## What it means

**A.** Today's conditions do not sharpen the odds. Out of sample, the model's calibration slope is about 0: the spread
it adds around the Lens's rate is noise. IV rank and VIX rank even change sign between the fit and test years. The rate
the Lens shows now (per instrument and days-to-expiry bucket, with the all-horizon fallback) is as good as it gets with
these inputs.

**B.** The options' own IV is the better forecast of the next month's moves. A forecast from recent price ranges is
11% worse on its own and adds nothing significant beside IV. The fitted IV coefficient is below 1 (0.85 indices,
0.78 stocks), the usual premium: IV runs above what follows *on average*, but the size of that gap is not predictable
day to day from price history. So "options price X%, recent moves say Y%" would be a second number with no extra
information. It stays out.

## One finding that held anyway (not a pass)

For stocks, a **results date before the expiry** lowers the share of times the price ended inside the range. It holds
in both periods and in every year but 2020:

| Stocks, front expiry | 2019–2023 | 2024–2026 |
|---|---|---|
| no results before expiry | 62.8% (16,676 days) | 59.1% (11,206) |
| results before expiry | 56.5% (4,043) | 51.5% (2,692) |

The Lens now shows the same rate for both (≈ 61%), so on a stock with results ahead it overstates the odds by about
7–8 points. This is not a forecasting claim or a mispricing claim: a results move is a jump, and a jump-shaped
distribution ends inside its mean move less often than a smooth one, even when the straddle prices it fairly. It is a
base rate of the same kind the Lens already shows.

Because it is one input picked out of a bundle that failed, it is **not** shipped on this study's authority. Showing it
is the owner's call (proposal: on a stock page, when results fall before the expiry, the odds use that stock's
"results ahead" rate and say so).

Two baseline fixes after the first run (see the spec's change log). The earlier numbers: first run, indices −0.56%,
stocks −0.14%; second run (baseline fitted on feature-complete rows only), indices −0.54%, stocks −0.18%. All fail,
the same verdict.
