# Warehouse research — real NSE option prices and positioning

Generated 2026-12-05 18:55 IST. Data: NSE F&O bhavcopy and participant-wise OI (the `warehouse` release), index closes from the bhavcopy or Yahoo. 12,749 option trades simulated.

## 1. The volatility premium, traded on real prices

Opened at the close k sessions before expiry at bhavcopy closing prices worsened by a half-spread and a tick, plus brokerage, STT, exchange, GST, stamp and exercise STT; held to cash settlement. ₹ figures are per lot at today's lot sizes (NIFTY 65, BANKNIFTY 30). Benjamini-Hochberg across all rows below.

**The rolling validation is re-inspected every week, so it is not an untouched holdout. A paper candidate still needs a cost-inclusive paper trial before real money.**

| verdict | strategy | index | k | trades | mean ₹/lot | t | rolling validation ₹/lot | win | worst ₹ | max DD ₹ | Sharpe | capital |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **NO EDGE** | short_strangle_20d | BANKNIFTY | 1 | 330 | +998 | +3.02 | +658 | 82% | -50,684 | -50,684 | 0.98 | ₹232,687 |
| **NO EDGE** | short_straddle_ivrv | BANKNIFTY | 1 | 277 | +1,624 | +2.95 | +1,295 | 66% | -60,499 | -82,642 | 1.02 | ₹232,687 |
| **NO EDGE** | short_strangle_20d | NIFTY | 1 | 408 | +613 | +2.74 | +658 | 77% | -39,441 | -41,312 | 0.91 | ₹200,058 |
| **NO EDGE** | short_straddle | BANKNIFTY | 1 | 330 | +1,382 | +2.67 | +1,147 | 64% | -60,499 | -78,078 | 0.93 | ₹232,687 |
| **NO EDGE** | short_straddle_ivrv | NIFTY | 1 | 334 | +838 | +2.58 | +1,135 | 61% | -44,840 | -53,950 | 0.83 | ₹203,974 |
| **NO EDGE** | short_straddle | NIFTY | 1 | 409 | +666 | +2.25 | +999 | 61% | -44,840 | -64,612 | 0.69 | ₹200,058 |
| **NO EDGE** | short_strangle_20d | NIFTY | 3 | 406 | +689 | +2.00 | +884 | 74% | -60,362 | -75,760 | 0.64 | ₹201,967 |
| **NO EDGE** | iron_condor_20_10 | BANKNIFTY | 1 | 329 | +323 | +1.82 | -8 | 78% | -18,655 | -29,071 | 0.69 | ₹10,035 |
| **NO EDGE** | iron_fly | NIFTY | 1 | 409 | -239 | -1.79 | -181 | 42% | -9,968 | -122,894 | -0.54 | ₹4,539 |
| **NO EDGE** | bear_call_30_15 | BANKNIFTY | 1 | 330 | +287 | +1.65 | +309 | 80% | -32,893 | -46,728 | 0.59 | ₹9,601 |
| **NO EDGE** | bear_call_30_15 | NIFTY | 1 | 398 | +137 | +1.42 | +455 | 76% | -8,529 | -25,897 | 0.47 | ₹7,921 |
| **NO EDGE** | short_straddle | NIFTY | 3 | 406 | +801 | +1.38 | +1,523 | 59% | -72,856 | -182,745 | 0.48 | ₹201,967 |
| **NO EDGE** | iron_fly_ivrv | NIFTY | 1 | 334 | -178 | -1.17 | -131 | 42% | -8,908 | -82,889 | -0.37 | ₹4,333 |
| **NO EDGE** | iron_fly_ivrv | NIFTY | 3 | 306 | -392 | -1.15 | +450 | 41% | -17,736 | -191,773 | -0.45 | ₹6,780 |
| **NO EDGE** | bull_put_30_15 | NIFTY | 1 | 406 | -118 | -1.06 | -211 | 74% | -10,587 | -56,221 | -0.33 | ₹8,432 |
| **NO EDGE** | iron_condor_20_10 | BANKNIFTY | 5 | 237 | -395 | -1.05 | -1,013 | 70% | -21,436 | -136,629 | -0.33 | ₹18,178 |
| **NO EDGE** | iron_fly_ivrv | BANKNIFTY | 1 | 277 | +274 | +1.04 | +251 | 49% | -13,081 | -50,270 | 0.37 | ₹5,630 |
| **NO EDGE** | iron_fly | NIFTY | 5 | 297 | -418 | -1.03 | -570 | 42% | -13,297 | -174,062 | -0.39 | ₹8,628 |
| **NO EDGE** | bear_call_30_15 | NIFTY | 5 | 297 | -243 | -0.96 | -74 | 71% | -14,825 | -133,840 | -0.31 | ₹12,828 |
| **NO EDGE** | short_strangle_20d | NIFTY | 5 | 297 | +448 | +0.92 | +1,060 | 73% | -47,925 | -91,982 | 0.29 | ₹197,727 |
| **NO EDGE** | iron_condor_20_10 | NIFTY | 1 | 401 | +87 | +0.83 | +153 | 74% | -10,818 | -28,113 | 0.27 | ₹8,535 |
| **NO EDGE** | bull_put_30_15 | NIFTY | 5 | 297 | +249 | +0.80 | -371 | 78% | -22,104 | -87,064 | 0.30 | ₹16,250 |
| **NO EDGE** | iron_fly_ivrv | NIFTY | 5 | 203 | -387 | -0.74 | -308 | 40% | -13,297 | -125,049 | -0.29 | ₹8,541 |
| **NO EDGE** | iron_fly | BANKNIFTY | 5 | 239 | -355 | -0.72 | -1,155 | 43% | -16,232 | -166,849 | -0.23 | ₹11,459 |
| **NO EDGE** | bear_call_30_15 | NIFTY | 3 | 406 | -124 | -0.69 | +369 | 72% | -27,113 | -135,529 | -0.23 | ₹10,698 |
| **NO EDGE** | iron_fly | BANKNIFTY | 1 | 330 | +153 | +0.65 | +272 | 48% | -13,081 | -83,097 | 0.22 | ₹5,636 |
| **NO EDGE** | iron_fly | NIFTY | 3 | 406 | -144 | -0.51 | +228 | 43% | -17,736 | -163,097 | -0.19 | ₹7,083 |
| **NO EDGE** | bull_put_30_15 | NIFTY | 3 | 406 | +87 | +0.42 | -158 | 79% | -20,555 | -76,183 | 0.15 | ₹13,656 |
| **NO EDGE** | short_strangle_20d | BANKNIFTY | 5 | 238 | +287 | +0.37 | -158 | 72% | -99,059 | -131,040 | 0.11 | ₹221,673 |
| **NO EDGE** | short_straddle_ivrv | NIFTY | 3 | 306 | +256 | +0.36 | +1,293 | 57% | -72,856 | -185,658 | 0.14 | ₹197,335 |
| **NO EDGE** | short_straddle | NIFTY | 5 | 297 | +259 | +0.33 | +607 | 59% | -56,699 | -190,289 | 0.11 | ₹197,727 |
| **NO EDGE** | iron_condor_20_10 | NIFTY | 5 | 297 | +79 | +0.32 | +4 | 69% | -18,637 | -74,061 | 0.10 | ₹15,464 |
| **NO EDGE** | bull_put_30_15 | BANKNIFTY | 1 | 330 | +50 | +0.30 | -126 | 75% | -19,316 | -41,725 | 0.10 | ₹10,166 |
| **NO EDGE** | short_straddle_ivrv | BANKNIFTY | 5 | 164 | +345 | +0.24 | -306 | 59% | -112,188 | -177,374 | 0.08 | ₹199,757 |
| **NO EDGE** | short_straddle_ivrv | NIFTY | 5 | 203 | +226 | +0.20 | +662 | 59% | -56,699 | -199,824 | 0.08 | ₹197,727 |
| **NO EDGE** | iron_condor_20_10 | NIFTY | 3 | 405 | +24 | +0.13 | +141 | 68% | -14,735 | -85,145 | 0.04 | ₹13,497 |
| **NO EDGE** | bear_call_30_15 | BANKNIFTY | 5 | 239 | -23 | -0.06 | +550 | 74% | -21,533 | -74,441 | -0.02 | ₹17,277 |
| **NO EDGE** | iron_fly_ivrv | BANKNIFTY | 5 | 164 | +15 | +0.02 | -1,377 | 43% | -16,232 | -100,468 | 0.01 | ₹11,103 |
| **NO EDGE** | bull_put_30_15 | BANKNIFTY | 5 | 238 | -8 | -0.02 | -1,597 | 76% | -26,760 | -149,666 | -0.01 | ₹19,885 |
| **NO EDGE** | short_straddle | BANKNIFTY | 5 | 239 | +11 | +0.01 | -814 | 59% | -112,188 | -192,506 | 0.00 | ₹221,673 |

### Scorecards: the strongest results through every gate

DSR counts all 40 strategy tests as trials. Capital = the margin or max loss above; ruin is a bootstrap of the trade sequence over as many expiries as were tested.

**short_strangle_20d · BANKNIFTY · k=1** — fails: DSR ≥ 0.95

| layer | metric | value |
|---|---|---:|
| 1 edge | N · win rate | 330 · 82% |
| 1 edge | expectancy (W·AvgWin − L·AvgLoss) | ₹+998 |
| 1 edge | avg win / avg loss | ₹3,150 / ₹-8,492 |
| 1 edge | profit factor · SQN | 1.64 · 2.75 |
| 2 risk | Sharpe · Sortino (annualised) · Calmar | 0.98 · 1.10 · 0.99 |
| 2 risk | Omega(0) | 1.64 |
| 2 tail | skew · excess kurtosis | -4.61 · 27.91 |
| 2 tail | VaR 95 / 99 per trade | ₹8,604 / ₹26,607 |
| 2 tail | CVaR 95 / 99 per trade | ₹21,274 / ₹42,290 |
| 2 tail | Cornish-Fisher VaR 95 / 99 | ₹12,121 / ₹26,849 |
| 2 drawdown | max DD | ₹-50,684 (-18.1%) |
| 2 drawdown | longest under water · recovery from max DD | 30 · 9 trades |
| 2 drawdown | Ulcer Index | 3.47 |
| 3 friction | slippage break-even per trade | ₹+998 (+9.0 bps of notional) |
| 5 robustness | Sharpe IS → OOS · OOS efficiency | 1.16 → 0.63 · 0.55 |
| 5 robustness | PSR · DSR (40 trials) | 0.978 · 0.660 |
| ruin | P(−50%) · P(ruin) over 330 trades | 1.9% · 0.0% |

Flags: negative skew -4.61: small frequent gains, rare large losses; fat tails: excess kurtosis 27.9.


**short_straddle_ivrv · BANKNIFTY · k=1** — fails: N ≥ 300, DSR ≥ 0.95

| layer | metric | value |
|---|---|---:|
| 1 edge | N · win rate | 277 · 66% |
| 1 edge | expectancy (W·AvgWin − L·AvgLoss) | ₹+1,624 |
| 1 edge | avg win / avg loss | ₹6,360 / ₹-7,450 |
| 1 edge | profit factor · SQN | 1.64 · 2.88 |
| 2 risk | Sharpe · Sortino (annualised) · Calmar | 1.02 · 1.34 · 0.95 |
| 2 risk | Omega(0) | 1.64 |
| 2 tail | skew · excess kurtosis | -2.14 · 10.92 |
| 2 tail | VaR 95 / 99 per trade | ₹12,430 / ₹30,768 |
| 2 tail | CVaR 95 / 99 per trade | ₹25,389 / ₹48,568 |
| 2 tail | Cornish-Fisher VaR 95 / 99 | ₹16,662 / ₹42,841 |
| 2 drawdown | max DD | ₹-82,642 (-25.9%) |
| 2 drawdown | longest under water · recovery from max DD | 41 · 18 trades |
| 2 drawdown | Ulcer Index | 5.41 |
| 3 friction | slippage break-even per trade | ₹+1,624 (+14.4 bps of notional) |
| 5 robustness | Sharpe IS → OOS · OOS efficiency | 1.16 → 0.77 · 0.67 |
| 5 robustness | PSR · DSR (40 trials) | 0.991 · 0.714 |
| ruin | P(−50%) · P(ruin) over 277 trades | 2.4% · 0.1% |

Flags: negative skew -2.14: small frequent gains, rare large losses; fat tails: excess kurtosis 10.9.


**short_strangle_20d · NIFTY · k=1** — fails: profit factor > 1.5, DSR ≥ 0.95

| layer | metric | value |
|---|---|---:|
| 1 edge | N · win rate | 408 · 77% |
| 1 edge | expectancy (W·AvgWin − L·AvgLoss) | ₹+613 |
| 1 edge | avg win / avg loss | ₹2,412 / ₹-5,395 |
| 1 edge | profit factor · SQN | 1.49 · 2.54 |
| 2 risk | Sharpe · Sortino (annualised) · Calmar | 0.91 · 1.03 · 0.91 |
| 2 risk | Omega(0) | 1.49 |
| 2 tail | skew · excess kurtosis | -4.21 · 26.00 |
| 2 tail | VaR 95 / 99 per trade | ₹7,727 / ₹19,036 |
| 2 tail | CVaR 95 / 99 per trade | ₹15,456 / ₹29,694 |
| 2 tail | Cornish-Fisher VaR 95 / 99 | ₹9,066 / ₹22,884 |
| 2 drawdown | max DD | ₹-41,312 (-17.5%) |
| 2 drawdown | longest under water · recovery from max DD | 52 · 38 trades |
| 2 drawdown | Ulcer Index | 4.76 |
| 3 friction | slippage break-even per trade | ₹+613 (+5.2 bps of notional) |
| 5 robustness | Sharpe IS → OOS · OOS efficiency | 0.95 → 0.85 · 0.89 |
| 5 robustness | PSR · DSR (40 trials) | 0.976 · 0.607 |
| ruin | P(−50%) · P(ruin) over 408 trades | 1.7% · 0.0% |

Flags: negative skew -4.21: small frequent gains, rare large losses; fat tails: excess kurtosis 26.0.


### Parameter stability (every delta target and the wing ±10%)

| strategy | index | k | base ₹/lot | −10% | +10% | verdict |
|---|---|---:|---:|---:|---:|---|
| short_strangle_20d | BANKNIFTY | 1 | +998 | +870 | +1,076 | stable |
| short_straddle_ivrv | BANKNIFTY | 1 | +1,624 | — | — | no parameters to perturb (ATM strikes) |
| short_strangle_20d | NIFTY | 1 | +613 | +560 | +628 | stable |

### Futures term structure (near and next month, from the bhavcopy)

| index | days | carry now | carry median | roll yield median | backwardation days |
|---|---:|---:|---:|---:|---:|
| NIFTY | 1,792 | 8.20% | 5.04% | 5.03% | 11.9% |
| BANKNIFTY | 1,794 | 11.07% | 6.03% | 4.92% | 10.0% |

Fair carry ≈ r − q = 5.3%: carry well above it means longs pay up for leverage; below, selling pressure in futures.

### The volatility surface's moving parts (PCA of daily IV changes, 15–45 day expiry)

- **NIFTY** (798 days): PC1 71% · PC2 11% · PC3 10% of the variance (read the loadings: PC1 ≈ level, PC2 ≈ skew, PC3 ≈ curvature).
- **BANKNIFTY** (1,200 days): PC1 74% · PC2 8% · PC3 6% of the variance (read the loadings: PC1 ≈ level, PC2 ≈ skew, PC3 ≈ curvature).

India VIX 15.06: IV rank 32%, IV percentile 61% over the last year.


## 2. Positioning (participant-wise OI)

Signals known after the close, traded from the next open. Effect in basis points of the index per trade; the cost hurdle is one lot of a 0.35Δ option in and out.

| verdict | id | index | hypothesis | n | effect bps | t | p | rolling validation bps |
|---|---|---|---|---:|---:|---:|---:|---:|
| **NO EDGE** | P2 | NIFTY | FII long ratio at a 1-yr extreme → fade it over 5 sessions | 215 | -26.6 | -2.02 | 0.044 | +14.1 |
| **NO EDGE** | P1 | NIFTY | FII index-futures net change → next session, open→close | 1,964 | +3.7 | +1.73 | 0.085 | -2.1 |
| **NO EDGE** | P1 | BANKNIFTY | FII index-futures net change → next session, open→close | 1,964 | +4.7 | +1.58 | 0.114 | -3.0 |
| **NO EDGE** | P2 | BANKNIFTY | FII long ratio at a 1-yr extreme → fade it over 5 sessions | 215 | -31.9 | -1.51 | 0.134 | +31.0 |
| **NO EDGE** | P5 | NIFTY | FII futures net 5-day change → next 5 sessions | 392 | +14.6 | +1.34 | 0.180 | +15.0 |
| **NO EDGE** | P5 | BANKNIFTY | FII futures net 5-day change → next 5 sessions | 392 | +14.7 | +1.01 | 0.315 | +17.3 |
| **NO EDGE** | P3 | NIFTY | Client index-futures net change, contrarian → next session | 1,964 | +1.6 | +0.90 | 0.368 | -1.8 |
| **NO EDGE** | P3 | BANKNIFTY | Client index-futures net change, contrarian → next session | 1,964 | +1.7 | +0.69 | 0.489 | -4.3 |
| **NO EDGE** | P4 | NIFTY | FII index-options net (calls − puts) change → next session | 1,964 | +0.7 | +0.37 | 0.714 | -2.7 |
| **NO EDGE** | P4 | BANKNIFTY | FII index-options net (calls − puts) change → next session | 1,964 | +0.7 | +0.28 | 0.781 | -4.6 |

## 3. When does buying options pay? (the ATM straddle, real prices)

The nearest expiry's ATM straddle, bought and sold at bhavcopy prices with a half-spread and a tick each way on each leg (and fees). **Intraday**: bought at the opening prints at the strike nearest the index's open, sold at the close: what a buyer who squares off by the close lives through. **Overnight**: bought at the close, sold at the next close. P&L is on the premium paid. Move ratio: the index's |move| over the span against the move the straddle's own IV priced for a session (IV/√252·√(2/π)); the intraday span leaves out the overnight gap, so read it across rows, not against 1. FDR within each index × horizon × grouping; a verdict needs the newest third to keep the sign.

- **BANKNIFTY intraday**: 1,953 sessions 2019-01-01 → 2026-12-04; mean -5.4% on the premium, 30% of sessions profitable, median premium 1.65% of the index.
- **BANKNIFTY overnight**: 1,621 sessions 2019-01-01 → 2026-12-03; mean -5.7% on the premium, 29% of sessions profitable, median premium 1.59% of the index.
- **NIFTY intraday**: 1,953 sessions 2019-01-02 → 2026-12-04; mean -6.0% on the premium, 31% of sessions profitable, median premium 1.07% of the index.
- **NIFTY overnight**: 1,544 sessions 2019-01-02 → 2026-12-03; mean -5.6% on the premium, 31% of sessions profitable, median premium 1.01% of the index.

| verdict | index | horizon | by | group | n | mean | median | t | win | move ratio | realised > implied | discovery | validation |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **BUYERS LOSE** | BANKNIFTY | intraday | days to expiry | 0 (expiry day) | 333 | -18.7% | -34.5% | -5.30 | 32% | 0.29× | 5% | -19.8% | -16.7% |
| **NO EDGE** | BANKNIFTY | intraday | days to expiry | 1 | 333 | -3.8% | -16.7% | -2.05 | 29% | 0.41× | 17% | -6.4% | +1.3% |
| **BUYERS LOSE** | BANKNIFTY | intraday | days to expiry | 2 | 332 | -5.4% | -10.1% | -4.24 | 25% | 0.45× | 13% | -5.7% | -4.7% |
| **NO EDGE** | BANKNIFTY | intraday | days to expiry | 3 | 325 | +0.3% | -7.0% | +0.24 | 33% | 0.59× | 25% | +2.4% | -3.8% |
| **NO EDGE** | BANKNIFTY | intraday | days to expiry | 4–5 | 280 | -1.7% | -6.1% | -1.17 | 31% | 0.56× | 27% | -1.1% | -3.0% |
| **BUYERS LOSE** | BANKNIFTY | intraday | days to expiry | 6–10 | 123 | -3.5% | -5.0% | -5.42 | 27% | 0.63× | 22% | -3.2% | -4.0% |
| **BUYERS LOSE** | BANKNIFTY | intraday | days to expiry | 11+ | 227 | -2.2% | -3.5% | -5.25 | 29% | 0.58× | 29% | -2.8% | -1.2% |
| **NO EDGE** | BANKNIFTY | intraday | weekday | Mon | 389 | +0.1% | -5.6% | +0.09 | 33% | 0.56× | 22% | +0.5% | -0.6% |
| **BUYERS LOSE** | BANKNIFTY | intraday | weekday | Tue | 391 | -5.8% | -8.7% | -3.57 | 27% | 0.48× | 16% | -4.8% | -7.7% |
| **BUYERS LOSE** | BANKNIFTY | intraday | weekday | Wed | 391 | -6.3% | -10.3% | -3.04 | 27% | 0.40× | 15% | -4.6% | -9.7% |
| **BUYERS LOSE** | BANKNIFTY | intraday | weekday | Thu | 395 | -13.1% | -9.1% | -4.85 | 30% | 0.38× | 11% | -17.4% | -4.7% |
| **NO EDGE** | BANKNIFTY | intraday | weekday | Fri | 387 | -2.0% | -5.6% | -1.76 | 30% | 0.61× | 30% | -2.6% | -0.8% |
| **BUYERS LOSE** | BANKNIFTY | overnight | days to expiry | 1 | 333 | -15.9% | -34.5% | -3.89 | 32% | 0.60× | 25% | -15.7% | -16.3% |
| **NO EDGE** | BANKNIFTY | overnight | days to expiry | 2 | 332 | -6.6% | -18.8% | -3.42 | 24% | 0.61× | 27% | -8.9% | -2.0% |
| **BUYERS LOSE** | BANKNIFTY | overnight | days to expiry | 3 | 323 | -5.5% | -13.3% | -3.87 | 24% | 0.59× | 25% | -5.5% | -5.4% |
| **NO EDGE** | BANKNIFTY | overnight | days to expiry | 4–5 | 280 | +2.3% | -6.8% | +1.60 | 34% | 0.89× | 45% | +3.1% | +0.9% |
| **BUYERS LOSE** | BANKNIFTY | overnight | days to expiry | 6–10 | 124 | -3.6% | -5.5% | -4.63 | 22% | 0.67× | 31% | -2.3% | -6.1% |
| **NO EDGE** | BANKNIFTY | overnight | days to expiry | 11+ | 229 | -0.6% | -2.6% | -0.91 | 32% | 0.72× | 33% | -1.4% | +1.0% |
| **BUYERS LOSE** | BANKNIFTY | overnight | weekday | Mon | 386 | -7.4% | -11.2% | -4.91 | 24% | 0.57× | 25% | -7.1% | -8.0% |
| **BUYERS LOSE** | BANKNIFTY | overnight | weekday | Tue | 373 | -7.9% | -11.0% | -3.46 | 25% | 0.61× | 24% | -8.2% | -7.2% |
| **BUYERS LOSE** | BANKNIFTY | overnight | weekday | Wed | 326 | -12.4% | -9.0% | -3.51 | 30% | 0.60× | 26% | -15.7% | -5.9% |
| **NO EDGE** | BANKNIFTY | overnight | weekday | Thu | 148 | -0.5% | -4.2% | -0.37 | 36% | 0.88× | 43% | -1.7% | +2.0% |
| **NO EDGE** | BANKNIFTY | overnight | weekday | Fri | 385 | +1.9% | -6.1% | +1.44 | 32% | 0.85× | 41% | +2.2% | +1.3% |
| **BUYERS LOSE** | NIFTY | intraday | days to expiry | 0 (expiry day) | 410 | -13.5% | -29.5% | -4.35 | 32% | 0.31× | 5% | -13.5% | -13.3% |
| **BUYERS LOSE** | NIFTY | intraday | days to expiry | 1 | 409 | -7.2% | -14.4% | -4.79 | 27% | 0.47× | 13% | -5.7% | -10.3% |
| **BUYERS LOSE** | NIFTY | intraday | days to expiry | 2 | 408 | -4.5% | -9.8% | -4.07 | 32% | 0.48× | 17% | -4.9% | -3.5% |
| **NO EDGE** | NIFTY | intraday | days to expiry | 3 | 402 | -2.2% | -8.5% | -2.07 | 32% | 0.52× | 22% | -1.0% | -4.8% |
| **NO EDGE** | NIFTY | intraday | days to expiry | 4–5 | 302 | -1.4% | -6.8% | -1.09 | 34% | 0.55× | 29% | -1.2% | -1.8% |
| **NO EDGE** | NIFTY | intraday | weekday | Mon | 389 | -2.8% | -8.3% | -2.09 | 33% | 0.50× | 19% | -1.3% | -5.7% |
| **BUYERS LOSE** | NIFTY | intraday | weekday | Tue | 390 | -6.5% | -11.0% | -3.40 | 31% | 0.43× | 14% | -4.0% | -11.5% |
| **BUYERS LOSE** | NIFTY | intraday | weekday | Wed | 391 | -7.3% | -12.5% | -4.47 | 26% | 0.44× | 13% | -5.5% | -10.9% |
| **NO EDGE** | NIFTY | intraday | weekday | Thu | 395 | -10.8% | -20.0% | -3.61 | 31% | 0.33× | 8% | -14.5% | -3.5% |
| **NO EDGE** | NIFTY | intraday | weekday | Fri | 387 | -2.2% | -7.0% | -2.00 | 35% | 0.61× | 31% | -2.6% | -1.5% |
| **BUYERS LOSE** | NIFTY | overnight | days to expiry | 1 | 410 | -10.3% | -24.8% | -3.08 | 35% | 0.65× | 29% | -9.9% | -10.9% |
| **BUYERS LOSE** | NIFTY | overnight | days to expiry | 2 | 409 | -7.5% | -14.5% | -5.17 | 30% | 0.70× | 27% | -7.0% | -8.3% |
| **NO EDGE** | NIFTY | overnight | days to expiry | 3 | 401 | -3.7% | -12.4% | -2.85 | 28% | 0.69× | 30% | -4.9% | -1.3% |
| **NO EDGE** | NIFTY | overnight | days to expiry | 4–5 | 302 | +0.6% | -8.6% | +0.43 | 34% | 0.89× | 43% | +1.5% | -1.1% |
| **BUYERS LOSE** | NIFTY | overnight | weekday | Mon | 382 | -8.0% | -14.4% | -4.99 | 25% | 0.58× | 23% | -5.9% | -12.1% |
| **NO EDGE** | NIFTY | overnight | weekday | Tue | 331 | -8.7% | -14.5% | -4.24 | 28% | 0.63× | 25% | -10.2% | -5.7% |
| **NO EDGE** | NIFTY | overnight | weekday | Wed | 376 | -8.0% | -15.5% | -2.32 | 34% | 0.65× | 29% | -9.8% | -4.4% |
| **NO EDGE** | NIFTY | overnight | weekday | Thu | 67 | -0.1% | -6.4% | -0.04 | 36% | 0.86× | 43% | +1.1% | -2.3% |
| **NO EDGE** | NIFTY | overnight | weekday | Fri | 385 | +1.0% | -8.0% | +0.66 | 38% | 0.95× | 46% | +1.0% | +0.8% |
