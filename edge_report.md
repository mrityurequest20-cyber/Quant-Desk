# Edge research — NIFTY & BANKNIFTY, with global markets

Generated 2026-12-05 18:52 IST. Data: Yahoo Finance.

- daily NIFTY: 17-Sep-2007 → 04-Dec-2026 (4,714 bars)
- daily BANKNIFTY: 17-Sep-2007 → 04-Dec-2026 (4,729 bars)
- daily INDIAVIX: 03-Mar-2008 → 04-Dec-2026 (4,595 bars)
- hourly NIFTY: 20-Dec-2023 → 04-Dec-2026 (5,075 bars)
- hourly BANKNIFTY: 20-Dec-2023 → 04-Dec-2026 (5,075 bars)
- m5 NIFTY: 07-Sep-2026 → 04-Dec-2026 (4,496 bars)
- m5 BANKNIFTY: 07-Sep-2026 → 04-Dec-2026 (4,496 bars)
- global daily: 18 markets
- global m5: 13 markets

87 pre-registered tests · Benjamini–Hochberg q = 0.10 · rolling validation = newest third · cost hurdle NIFTY 4.2 pts, BANKNIFTY 9.5 pts per round trip

**Validation is re-inspected on every report, so it is not an untouched holdout.** A paper candidate is forward-tested by the paper desk; real money waits for the paper gate (`quantdesk intraday paper-gate`).

Effect/trade is for the side the test states; a negative effect means the edge is the *opposite* side.

| Verdict | ID | Market | Hypothesis | N | Effect/trade | t | p | Rolling validation | BH |
|---|---|---|---|---:|---:|---:|---:|---:|:-:|
| **PAPER CANDIDATE** | D1 | NIFTY | Intraday drift: long from the open to the close, every day | 4,714 | -5.5 bps (-14.1 pts) | -3.34 | 0.001 | -4.3 bps, p 0.01 | ✓ |
| **NEEDS MARGIN** | V1 | NIFTY | Volatility risk premium: India VIX minus the next 21 days' realised vol | 4,577 | +2.96 vol pts | +6.92 | 0.000 | p 0.00 | ✓ |
| **NO EDGE** | G-NQ | NIFTY | Nasdaq 100 futures prior session → trade NIFTY-side with it, open→close | 4,700 | +5.9 bps (+15.2 pts) | +3.24 | 0.001 | -4.6 bps, p 0.99 | ✓ |
| **NO EDGE** | G-NASDAQ | NIFTY | Nasdaq Composite prior session → trade NIFTY-side with it, open→close | 4,713 | +5.9 bps (+15.0 pts) | +3.00 | 0.003 | -3.9 bps, p 0.98 | ✓ |
| **NO EDGE** | G-FTSE | BANKNIFTY | FTSE 100 prior session → trade with it, open→close | 4,722 | -5.7 bps (-36.4 pts) | -2.81 | 0.005 | +0.0 bps, p 0.51 | ✓ |
| **NO EDGE** | G-DJI | NIFTY | Dow Jones prior session → trade NIFTY-side with it, open→close | 4,711 | +4.9 bps (+12.6 pts) | +2.70 | 0.007 | -1.5 bps, p 0.79 | ✓ |
| **NO EDGE** | G-GOLD | BANKNIFTY | Gold prior session → trade with it, open→close | 4,712 | -5.7 bps (-36.6 pts) | -2.65 | 0.008 | -0.3 bps, p 0.44 | ✓ |
| **NO EDGE** | G-BRENT | BANKNIFTY | Brent crude prior session → trade against it, open→close | 4,700 | +5.5 bps (+35.1 pts) | +2.59 | 0.010 | -1.4 bps, p 0.73 | ✓ |
| **NO EDGE** | M3 | NIFTY | 30-minute momentum: trade the last 30 minutes' direction for the next 30 | 600 | +1.6 bps (+4.1 pts) | +2.57 | 0.010 | +2.0 bps, p 0.03 | · |
| **NO EDGE** | G-SPX | NIFTY | S&P 500 prior session → trade NIFTY-side with it, open→close | 4,712 | +4.4 bps (+11.4 pts) | +2.53 | 0.011 | -4.1 bps, p 0.99 | ✓ |
| **NO EDGE** | M1 | NIFTY | Opening-range breakout: first 5m close outside the 30-min range, hold to 15:15 | 57 | +19.0 bps (+48.9 pts) | +2.61 | 0.012 | +16.9 bps, p 0.12 | · |
| **NO EDGE** | G-STOXX | BANKNIFTY | Euro Stoxx 50 prior session → trade with it, open→close | 4,722 | -5.3 bps (-34.2 pts) | -2.51 | 0.012 | -2.5 bps, p 0.16 | · |
| **NO EDGE** | G-USDINR | NIFTY | USD/INR prior session → trade NIFTY-side against it, open→close | 4,657 | +4.6 bps (+11.9 pts) | +2.51 | 0.012 | +1.2 bps, p 0.27 | · |
| **NO EDGE** | G-DAX | BANKNIFTY | DAX prior session → trade with it, open→close | 4,729 | -5.0 bps (-32.2 pts) | -2.39 | 0.017 | -2.8 bps, p 0.13 | · |
| **NO EDGE** | D1 | BANKNIFTY | Intraday drift: long from the open to the close, every day | 4,729 | -4.8 bps (-30.5 pts) | -2.32 | 0.021 | -0.9 bps, p 0.35 | · |
| **NO EDGE** | G-ES | NIFTY | S&P 500 futures prior session → trade NIFTY-side with it, open→close | 4,673 | +4.2 bps (+10.7 pts) | +2.27 | 0.024 | -4.2 bps, p 0.99 | ✓ |
| **NO EDGE** | D4 | NIFTY | Tuesday (weekly expiry): long open→close on Tuesdays | 947 | -7.6 bps (-19.6 pts) | -2.20 | 0.028 | -3.6 bps, p 0.22 | · |
| **NO EDGE** | G-DXY | BANKNIFTY | US dollar index prior session → trade against it, open→close | 4,679 | -4.4 bps (-28.1 pts) | -2.12 | 0.034 | -6.5 bps, p 0.01 | · |
| **NO EDGE** | L-USDINR | BANKNIFTY | USD/INR last 30 min → BANKNIFTY next 30 min (against it) | 586 | -1.8 bps (-11.8 pts) | -2.11 | 0.035 | -1.6 bps, p 0.18 | · |
| **NO EDGE** | L-ES | NIFTY | S&P 500 futures last 30 min → NIFTY next 30 min (with it) | 491 | +1.7 bps (+4.3 pts) | +2.05 | 0.041 | +0.5 bps, p 0.33 | · |
| **NO EDGE** | G-USVIX | NIFTY | CBOE VIX prior session → trade NIFTY-side against it, open→close | 4,694 | +3.6 bps (+9.2 pts) | +1.99 | 0.047 | -2.8 bps, p 0.95 | ✓ |
| **NO EDGE** | G-USVIX | BANKNIFTY | CBOE VIX prior session → trade against it, open→close | 4,709 | -4.4 bps (-28.1 pts) | -1.93 | 0.054 | -4.9 bps, p 0.02 | · |
| **NO EDGE** | G-KOSPI | NIFTY | Kospi prior session → trade NIFTY-side with it, open→close | 4,712 | +3.2 bps (+8.3 pts) | +1.85 | 0.065 | +1.4 bps, p 0.22 | · |
| **NO EDGE** | L-DXY | NIFTY | US dollar index last 30 min → NIFTY next 30 min (against it) | 492 | +1.6 bps (+4.1 pts) | +1.85 | 0.065 | +2.8 bps, p 0.01 | · |
| **NO EDGE** | D2 | NIFTY | Gap continuation: after a gap > 0.3%, trade in the gap's direction open→close | 1,876 | -3.9 bps (-10.1 pts) | -1.82 | 0.069 | -3.1 bps, p 0.15 | · |
| **NO EDGE** | D4 | BANKNIFTY | Tuesday (weekly expiry): long open→close on Tuesdays | 951 | -8.4 bps (-54.1 pts) | -1.80 | 0.073 | +0.8 bps, p 0.55 | · |
| **NO EDGE** | G-KOSPI | BANKNIFTY | Kospi prior session → trade with it, open→close | 4,727 | +3.4 bps (+21.6 pts) | +1.58 | 0.115 | +1.2 bps, p 0.31 | · |
| **NO EDGE** | D6 | NIFTY | After an India VIX jump > 10%: long the next day open→close | 168 | +18.9 bps (+48.4 pts) | +1.58 | 0.116 | +34.7 bps, p 0.02 | · |
| **NO EDGE** | G-DXY | NIFTY | US dollar index prior session → trade NIFTY-side against it, open→close | 4,664 | -2.7 bps (-6.9 pts) | -1.57 | 0.116 | -3.4 bps, p 0.03 | · |
| **NO EDGE** | G-SPX | BANKNIFTY | S&P 500 prior session → trade with it, open→close | 4,727 | -3.2 bps (-20.3 pts) | -1.51 | 0.130 | -3.6 bps, p 0.07 | · |
| **NO EDGE** | G-USDINR | BANKNIFTY | USD/INR prior session → trade against it, open→close | 4,672 | +3.3 bps (+20.9 pts) | +1.46 | 0.145 | +2.1 bps, p 0.20 | · |
| **NO EDGE** | G-DJI | BANKNIFTY | Dow Jones prior session → trade with it, open→close | 4,726 | -3.0 bps (-19.2 pts) | -1.42 | 0.155 | -1.4 bps, p 0.28 | · |
| **NO EDGE** | L-USDINR | NIFTY | USD/INR last 30 min → NIFTY next 30 min (against it) | 586 | -1.0 bps (-2.6 pts) | -1.41 | 0.158 | -0.1 bps, p 0.46 | · |
| **NO EDGE** | L-DAX | NIFTY | DAX last 30 min → NIFTY next 30 min (with it) | 164 | +1.9 bps (+4.8 pts) | +1.41 | 0.161 | +3.7 bps, p 0.04 | · |
| **NO EDGE** | G-ES | BANKNIFTY | S&P 500 futures prior session → trade with it, open→close | 4,688 | -2.8 bps (-18.1 pts) | -1.31 | 0.191 | -3.5 bps, p 0.08 | · |
| **NO EDGE** | G-N225 | NIFTY | Nikkei 225 prior session → trade NIFTY-side with it, open→close | 4,713 | +2.1 bps (+5.4 pts) | +1.26 | 0.208 | +1.7 bps, p 0.18 | · |
| **NO EDGE** | G-UST10 | NIFTY | US 10-year yield prior session → trade NIFTY-side against it, open→close | 4,643 | -2.4 bps (-6.1 pts) | -1.21 | 0.228 | +1.5 bps, p 0.80 | · |
| **NO EDGE** | H1 | NIFTY | First-hour momentum: trade the 09:15→10:15 direction from 10:15 to the close | 724 | +2.1 bps (+5.4 pts) | +1.17 | 0.244 | +3.3 bps, p 0.17 | · |
| **NO EDGE** | L-NQ | NIFTY | Nasdaq 100 futures last 30 min → NIFTY next 30 min (with it) | 495 | +0.9 bps (+2.3 pts) | +1.14 | 0.254 | -0.6 bps, p 0.68 | · |
| **NO EDGE** | L-DAX | BANKNIFTY | DAX last 30 min → BANKNIFTY next 30 min (with it) | 164 | +1.7 bps (+10.6 pts) | +1.13 | 0.260 | +2.3 bps, p 0.18 | · |
| **NO EDGE** | M1 | BANKNIFTY | Opening-range breakout: first 5m close outside the 30-min range, hold to 15:15 | 56 | +10.7 bps (+68.6 pts) | +1.06 | 0.295 | -1.9 bps, p 0.53 | · |
| **NO EDGE** | D3 | BANKNIFTY | Rebound: the day after a close-to-close fall > 1.5%, long open→close | 579 | -8.5 bps (-54.7 pts) | -1.05 | 0.296 | +6.0 bps, p 0.70 | · |
| **NO EDGE** | M2 | NIFTY | VWAP reversion: > 2σ from VWAP, fade it for 30 minutes | 152 | -1.2 bps (-3.1 pts) | -1.00 | 0.318 | -2.2 bps, p 0.18 | · |
| **NO EDGE** | L-DXY | BANKNIFTY | US dollar index last 30 min → BANKNIFTY next 30 min (against it) | 492 | +1.0 bps (+6.3 pts) | +0.99 | 0.321 | +2.7 bps, p 0.05 | · |
| **NO EDGE** | D6 | BANKNIFTY | After an India VIX jump > 10%: long the next day open→close | 168 | +14.4 bps (+92.5 pts) | +0.99 | 0.325 | +35.0 bps, p 0.01 | · |
| **NO EDGE** | G-HSI | NIFTY | Hang Seng prior session → trade NIFTY-side with it, open→close | 4,714 | +1.6 bps (+4.1 pts) | +0.97 | 0.333 | +0.0 bps, p 0.50 | · |
| **NO EDGE** | L-ES | BANKNIFTY | S&P 500 futures last 30 min → BANKNIFTY next 30 min (with it) | 491 | +1.0 bps (+6.2 pts) | +0.94 | 0.347 | +0.3 bps, p 0.44 | · |
| **NO EDGE** | L-FTSE | NIFTY | FTSE 100 last 30 min → NIFTY next 30 min (with it) | 164 | +1.1 bps (+2.7 pts) | +0.88 | 0.382 | +2.8 bps, p 0.10 | · |
| **NO EDGE** | G-N225 | BANKNIFTY | Nikkei 225 prior session → trade with it, open→close | 4,728 | +1.9 bps (+12.2 pts) | +0.87 | 0.382 | +2.3 bps, p 0.19 | · |
| **NO EDGE** | L-GOLD | NIFTY | Gold last 30 min → NIFTY next 30 min (with it) | 494 | +0.7 bps (+1.9 pts) | +0.86 | 0.389 | -0.0 bps, p 0.50 | · |
| **NO EDGE** | H1 | BANKNIFTY | First-hour momentum: trade the 09:15→10:15 direction from 10:15 to the close | 724 | -1.9 bps (-12.0 pts) | -0.83 | 0.408 | -0.9 bps, p 0.42 | · |
| **NO EDGE** | L-FTSE | BANKNIFTY | FTSE 100 last 30 min → BANKNIFTY next 30 min (with it) | 164 | +1.2 bps (+7.8 pts) | +0.82 | 0.411 | +4.3 bps, p 0.94 | · |
| **NO EDGE** | L-STOXX | NIFTY | Euro Stoxx 50 last 30 min → NIFTY next 30 min (with it) | 164 | +1.0 bps (+2.6 pts) | +0.78 | 0.438 | +2.3 bps, p 0.09 | · |
| **NO EDGE** | G-BRENT | NIFTY | Brent crude prior session → trade NIFTY-side against it, open→close | 4,686 | +1.2 bps (+3.1 pts) | +0.71 | 0.476 | -2.2 bps, p 0.90 | · |
| **NO EDGE** | L-BRENT | NIFTY | Brent crude last 30 min → NIFTY next 30 min (against it) | 492 | +0.4 bps (+1.1 pts) | +0.59 | 0.557 | +0.7 bps, p 0.28 | · |
| **NO EDGE** | G-NASDAQ | BANKNIFTY | Nasdaq Composite prior session → trade with it, open→close | 4,728 | -1.2 bps (-7.8 pts) | -0.57 | 0.569 | -4.7 bps, p 0.96 | · |
| **NO EDGE** | D5 | BANKNIFTY | Turn of the month (last day + first 3): long open→close | 928 | +3.1 bps (+20.1 pts) | +0.56 | 0.576 | +7.5 bps, p 0.12 | · |
| **NO EDGE** | L-SSE | NIFTY | Shanghai Composite last 30 min → NIFTY next 30 min (with it) | 165 | +0.6 bps (+1.6 pts) | +0.56 | 0.576 | +0.5 bps, p 0.41 | · |
| **NO EDGE** | M2 | BANKNIFTY | VWAP reversion: > 2σ from VWAP, fade it for 30 minutes | 137 | -1.1 bps (-6.9 pts) | -0.52 | 0.605 | -4.7 bps, p 0.84 | · |
| **NO EDGE** | G-HSI | BANKNIFTY | Hang Seng prior session → trade with it, open→close | 4,729 | +1.0 bps (+6.2 pts) | +0.49 | 0.623 | -0.8 bps, p 0.64 | · |
| **NO EDGE** | L-HSI | BANKNIFTY | Hang Seng last 30 min → BANKNIFTY next 30 min (with it) | 385 | -0.5 bps (-3.2 pts) | -0.49 | 0.627 | -1.8 bps, p 0.82 | · |
| **NO EDGE** | L-NQ | BANKNIFTY | Nasdaq 100 futures last 30 min → BANKNIFTY next 30 min (with it) | 495 | +0.5 bps (+3.0 pts) | +0.49 | 0.627 | -0.8 bps, p 0.67 | · |
| **NO EDGE** | H3 | BANKNIFTY | Late-day trend: trade the open→14:15 direction into the close | 724 | -0.6 bps (-3.6 pts) | -0.48 | 0.632 | -0.7 bps, p 0.35 | · |
| **NO EDGE** | H2 | BANKNIFTY | Intraday momentum (Gao et al.): overnight + first hour predicts the last hour (14:15→close) | 723 | +0.5 bps (+3.3 pts) | +0.45 | 0.649 | +3.8 bps, p 0.95 | · |
| **NO EDGE** | L-KOSPI | BANKNIFTY | Kospi last 30 min → BANKNIFTY next 30 min (with it) | 220 | -0.7 bps (-4.3 pts) | -0.45 | 0.656 | -1.0 bps, p 0.38 | · |
| **NO EDGE** | G-NQ | BANKNIFTY | Nasdaq 100 futures prior session → trade with it, open→close | 4,714 | -0.9 bps (-5.9 pts) | -0.43 | 0.667 | -6.3 bps, p 0.99 | · |
| **NO EDGE** | L-KOSPI | NIFTY | Kospi last 30 min → NIFTY next 30 min (with it) | 220 | +0.5 bps (+1.3 pts) | +0.42 | 0.675 | -0.6 bps, p 0.61 | · |
| **NO EDGE** | D3 | NIFTY | Rebound: the day after a close-to-close fall > 1.5%, long open→close | 360 | -4.0 bps (-10.2 pts) | -0.37 | 0.714 | +10.4 bps, p 0.86 | · |
| **NO EDGE** | L-BRENT | BANKNIFTY | Brent crude last 30 min → BANKNIFTY next 30 min (against it) | 492 | -0.3 bps (-2.1 pts) | -0.35 | 0.726 | +1.2 bps, p 0.73 | · |
| **NO EDGE** | H2 | NIFTY | Intraday momentum (Gao et al.): overnight + first hour predicts the last hour (14:15→close) | 724 | +0.4 bps (+0.9 pts) | +0.33 | 0.742 | +2.4 bps, p 0.89 | · |
| **NO EDGE** | L-STOXX | BANKNIFTY | Euro Stoxx 50 last 30 min → BANKNIFTY next 30 min (with it) | 164 | +0.5 bps (+3.0 pts) | +0.31 | 0.755 | +2.3 bps, p 0.83 | · |
| **NO EDGE** | H3 | NIFTY | Late-day trend: trade the open→14:15 direction into the close | 724 | +0.3 bps (+0.8 pts) | +0.30 | 0.763 | -0.6 bps, p 0.61 | · |
| **NO EDGE** | L-HSI | NIFTY | Hang Seng last 30 min → NIFTY next 30 min (with it) | 385 | +0.2 bps (+0.6 pts) | +0.29 | 0.770 | -1.4 bps, p 0.85 | · |
| **NO EDGE** | L-N225 | BANKNIFTY | Nikkei 225 last 30 min → BANKNIFTY next 30 min (with it) | 270 | -0.4 bps (-2.4 pts) | -0.28 | 0.776 | -0.5 bps, p 0.43 | · |
| **NO EDGE** | L-GOLD | BANKNIFTY | Gold last 30 min → BANKNIFTY next 30 min (with it) | 494 | +0.3 bps (+2.0 pts) | +0.28 | 0.780 | -0.5 bps, p 0.59 | · |
| **NO EDGE** | G-STOXX | NIFTY | Euro Stoxx 50 prior session → trade NIFTY-side with it, open→close | 4,707 | +0.5 bps (+1.3 pts) | +0.28 | 0.782 | -1.4 bps, p 0.79 | · |
| **NO EDGE** | G-FTSE | NIFTY | FTSE 100 prior session → trade NIFTY-side with it, open→close | 4,708 | -0.5 bps (-1.2 pts) | -0.28 | 0.782 | -0.1 bps, p 0.47 | · |
| **NO EDGE** | D5 | NIFTY | Turn of the month (last day + first 3): long open→close | 928 | +1.0 bps (+2.6 pts) | +0.27 | 0.785 | +2.2 bps, p 0.30 | · |
| **NO EDGE** | M3 | BANKNIFTY | 30-minute momentum: trade the last 30 minutes' direction for the next 30 | 600 | +0.2 bps (+1.4 pts) | +0.27 | 0.787 | +0.6 bps, p 0.36 | · |
| **NO EDGE** | G-GOLD | NIFTY | Gold prior session → trade NIFTY-side with it, open→close | 4,697 | -0.4 bps (-1.1 pts) | -0.25 | 0.804 | +2.1 bps, p 0.88 | · |
| **NO EDGE** | L-N225 | NIFTY | Nikkei 225 last 30 min → NIFTY next 30 min (with it) | 270 | +0.3 bps (+0.7 pts) | +0.23 | 0.816 | -2.1 bps, p 0.86 | · |
| **NO EDGE** | D2 | BANKNIFTY | Gap continuation: after a gap > 0.3%, trade in the gap's direction open→close | 2,589 | -0.7 bps (-4.8 pts) | -0.23 | 0.819 | -4.1 bps, p 0.85 | · |
| **NO EDGE** | G-DAX | NIFTY | DAX prior session → trade NIFTY-side with it, open→close | 4,714 | +0.3 bps (+0.9 pts) | +0.19 | 0.850 | -1.9 bps, p 0.85 | · |
| **NO EDGE** | G-SSE | BANKNIFTY | Shanghai Composite prior session → trade with it, open→close | 4,729 | +0.3 bps (+1.7 pts) | +0.13 | 0.893 | +2.0 bps, p 0.79 | · |
| **NO EDGE** | L-SSE | BANKNIFTY | Shanghai Composite last 30 min → BANKNIFTY next 30 min (with it) | 165 | -0.2 bps (-1.0 pts) | -0.10 | 0.922 | -1.6 bps, p 0.68 | · |
| **NO EDGE** | G-UST10 | BANKNIFTY | US 10-year yield prior session → trade against it, open→close | 4,657 | -0.1 bps (-0.9 pts) | -0.06 | 0.951 | -1.8 bps, p 0.77 | · |
| **NO EDGE** | G-SSE | NIFTY | Shanghai Composite prior session → trade NIFTY-side with it, open→close | 4,714 | -0.1 bps (-0.3 pts) | -0.06 | 0.954 | +1.5 bps, p 0.79 | · |

Notes:
- D1 NIFTY:  {"p_discovery": 0.008494444057430361}
- D2 NIFTY:  {"min_gap": 0.003, "p_discovery": 0.1326786743982829}
- D3 NIFTY:  {"fall": -0.015, "p_discovery": 0.4643983304910692}
- D4 NIFTY:  {"p_discovery": 0.03992570885469802}
- D5 NIFTY:  {"p_discovery": 0.9339095106627124}
- D6 NIFTY:  {"p_discovery": 0.4729498681780356}
- V1 NIFTY: in vol points ×100, not a return; harvested by selling options (margin) {"share_positive": 0.799, "mean_vix": 19.65}
- H1 NIFTY:  {"p_discovery": 0.4935033069666841}
- H2 NIFTY:  {"p_discovery": 0.5808497326658404}
- H3 NIFTY:  {"p_discovery": 0.501825477016638}
- M1 NIFTY:  {"p_discovery": 0.018833041621032935}
- M2 NIFTY:  {"p_discovery": 0.596001418661528}
- M3 NIFTY:  {"p_discovery": 0.06714357057350061}
- G-ES NIFTY:  {"p_discovery": 0.0010582484682019205}
- G-NQ NIFTY:  {"p_discovery": 9.046752194428788e-06}
- G-SPX NIFTY:  {"p_discovery": 0.00032711491159898856}
- G-NASDAQ NIFTY:  {"p_discovery": 7.643481451912074e-05}
- G-DJI NIFTY:  {"p_discovery": 0.0012168778875034033}
- G-N225 NIFTY:  {"p_discovery": 0.32875810516566834}
- G-HSI NIFTY:  {"p_discovery": 0.3118323228978783}
- G-KOSPI NIFTY:  {"p_discovery": 0.09070061174682595}
- G-SSE NIFTY:  {"p_discovery": 0.7162932564376463}
- G-STOXX NIFTY:  {"p_discovery": 0.5749401008437033}
- G-DAX NIFTY:  {"p_discovery": 0.5682376284515583}
- G-FTSE NIFTY:  {"p_discovery": 0.7894714497599336}
- G-USVIX NIFTY:  {"p_discovery": 0.007211173425782347}
- G-DXY NIFTY:  {"p_discovery": 0.32140983510399246}
- G-USDINR NIFTY:  {"p_discovery": 0.01492031984168847}
- G-BRENT NIFTY:  {"p_discovery": 0.22100591989610094}
- G-GOLD NIFTY:  {"p_discovery": 0.4803370400430931}
- G-UST10 NIFTY:  {"p_discovery": 0.11984594749067194}
- L-ES NIFTY:  {"p_discovery": 0.03652049488594793}
- L-NQ NIFTY:  {"p_discovery": 0.10775660626161784}
- L-N225 NIFTY:  {"p_discovery": 0.28805910362212855}
- L-HSI NIFTY:  {"p_discovery": 0.31640659318756126}
- L-KOSPI NIFTY:  {"p_discovery": 0.46990532820758507}
- L-SSE NIFTY:  {"p_discovery": 0.6055080315745026}
- L-STOXX NIFTY:  {"p_discovery": 0.8246384299747601}
- L-DAX NIFTY:  {"p_discovery": 0.5637907721347323}
- L-FTSE NIFTY:  {"p_discovery": 0.9050157431501648}
- L-DXY NIFTY:  {"p_discovery": 0.39322334324225006}
- L-USDINR NIFTY:  {"p_discovery": 0.08771093610226048}
- L-BRENT NIFTY:  {"p_discovery": 0.7546802755226675}
- L-GOLD NIFTY:  {"p_discovery": 0.31241594347838986}
- D1 BANKNIFTY:  {"p_discovery": 0.018177071897831826}
- D2 BANKNIFTY:  {"min_gap": 0.003, "p_discovery": 0.82999501676178}
- D3 BANKNIFTY:  {"fall": -0.015, "p_discovery": 0.1450243389725967}
- D4 BANKNIFTY:  {"p_discovery": 0.03870504359789755}
- D5 BANKNIFTY:  {"p_discovery": 0.901097335951081}
- D6 BANKNIFTY:  {"p_discovery": 0.834145995342799}
- H1 BANKNIFTY:  {"p_discovery": 0.3590092856906665}
- H2 BANKNIFTY:  {"p_discovery": 0.3772174852993752}
- H3 BANKNIFTY:  {"p_discovery": 0.7400452407815156}
- M1 BANKNIFTY:  {"p_discovery": 0.017776993639935842}
- M2 BANKNIFTY:  {"p_discovery": 0.6736724910458358}
- M3 BANKNIFTY:  {"p_discovery": 0.9810895128830527}
- G-ES BANKNIFTY:  {"p_discovery": 0.40702563300189315}
- G-NQ BANKNIFTY:  {"p_discovery": 0.5425226366594278}
- G-SPX BANKNIFTY:  {"p_discovery": 0.30790127805833356}
- G-NASDAQ BANKNIFTY:  {"p_discovery": 0.8615983928719229}
- G-DJI BANKNIFTY:  {"p_discovery": 0.1971151880114975}
- G-N225 BANKNIFTY:  {"p_discovery": 0.5629802559051689}
- G-HSI BANKNIFTY:  {"p_discovery": 0.508100320009196}
- G-KOSPI BANKNIFTY:  {"p_discovery": 0.13280758735740691}
- G-SSE BANKNIFTY:  {"p_discovery": 0.831908892871091}
- G-STOXX BANKNIFTY:  {"p_discovery": 0.021279201750097225}
- G-DAX BANKNIFTY:  {"p_discovery": 0.03449862994263784}
- G-FTSE BANKNIFTY:  {"p_discovery": 0.0020941887353730505}
- G-USVIX BANKNIFTY:  {"p_discovery": 0.19378289981901248}
- G-DXY BANKNIFTY:  {"p_discovery": 0.23657155217400075}
- G-USDINR BANKNIFTY:  {"p_discovery": 0.2173954157008347}
- G-BRENT BANKNIFTY:  {"p_discovery": 0.002280755843552236}
- G-GOLD BANKNIFTY:  {"p_discovery": 0.005227073230986636}
- G-UST10 BANKNIFTY:  {"p_discovery": 0.8247859359469822}
- L-ES BANKNIFTY:  {"p_discovery": 0.28790942670969993}
- L-NQ BANKNIFTY:  {"p_discovery": 0.3557930002397222}
- L-N225 BANKNIFTY:  {"p_discovery": 0.8303153247358961}
- L-HSI BANKNIFTY:  {"p_discovery": 0.901564351321675}
- L-KOSPI BANKNIFTY:  {"p_discovery": 0.7493003555634341}
- L-SSE BANKNIFTY:  {"p_discovery": 0.7398459142164092}
- L-STOXX BANKNIFTY:  {"p_discovery": 0.8181618385334788}
- L-DAX BANKNIFTY:  {"p_discovery": 0.46375313108974836}
- L-FTSE BANKNIFTY:  {"p_discovery": 0.8299466042341739}
- L-DXY BANKNIFTY:  {"p_discovery": 0.9121329787698782}
- L-USDINR BANKNIFTY:  {"p_discovery": 0.0420805996755404}
- L-BRENT BANKNIFTY:  {"p_discovery": 0.2872668768214848}
- L-GOLD BANKNIFTY:  {"p_discovery": 0.5646610103610191}

## Global links (how markets move together; not trades)

The opening gap happens before the desk can trade, and same-5-minute co-movement isn't a forecast; they explain *why* NIFTY is where it is, which is what the brain uses them for.

| From | To | What | N | β | corr | R² | t |
|---|---|---|---:|---:|---:|---:|---:|
| S&P 500 | BANKNIFTY | opening gap | 4,728 | +0.366 | +0.511 | 0.261 | +40.9 |
| Dow Jones | BANKNIFTY | opening gap | 4,728 | +0.382 | +0.503 | 0.253 | +40.1 |
| Nasdaq Composite | BANKNIFTY | opening gap | 4,728 | +0.303 | +0.482 | 0.233 | +37.9 |
| S&P 500 futures | BANKNIFTY | opening gap | 4,728 | +0.341 | +0.480 | 0.231 | +37.6 |
| Nasdaq 100 futures | BANKNIFTY | opening gap | 4,728 | +0.274 | +0.440 | 0.194 | +33.7 |
| S&P 500 | NIFTY | opening gap | 4,713 | +0.199 | +0.421 | 0.177 | +31.8 |
| Dow Jones | NIFTY | opening gap | 4,713 | +0.210 | +0.420 | 0.176 | +31.8 |
| Nasdaq Composite | NIFTY | opening gap | 4,713 | +0.173 | +0.416 | 0.173 | +31.4 |
| S&P 500 futures | NIFTY | opening gap | 4,713 | +0.183 | +0.391 | 0.153 | +29.2 |
| Nasdaq 100 futures | NIFTY | opening gap | 4,713 | +0.158 | +0.385 | 0.148 | +28.6 |
| CBOE VIX | BANKNIFTY | opening gap | 4,728 | -0.044 | -0.383 | 0.146 | -28.5 |
| CBOE VIX | NIFTY | opening gap | 4,713 | -0.029 | -0.380 | 0.144 | -28.2 |
| DAX | BANKNIFTY | opening gap | 4,728 | +0.224 | +0.334 | 0.111 | +24.4 |
| Euro Stoxx 50 | BANKNIFTY | opening gap | 4,728 | +0.208 | +0.317 | 0.101 | +23.0 |
| FTSE 100 | BANKNIFTY | opening gap | 4,728 | +0.238 | +0.295 | 0.087 | +21.3 |
| DAX | NIFTY | opening gap | 4,713 | +0.130 | +0.293 | 0.086 | +21.1 |
| Euro Stoxx 50 | NIFTY | opening gap | 4,713 | +0.118 | +0.273 | 0.075 | +19.5 |
| FTSE 100 | NIFTY | opening gap | 4,713 | +0.131 | +0.247 | 0.061 | +17.5 |
| US dollar index | NIFTY | opening gap | 4,713 | -0.186 | -0.152 | 0.023 | -10.5 |
| US dollar index | BANKNIFTY | opening gap | 4,728 | -0.241 | -0.130 | 0.017 | -9.0 |
| S&P 500 futures | BANKNIFTY | same 5 minutes | 3,166 | +0.472 | +0.149 | 0.022 | +8.5 |
| S&P 500 futures | NIFTY | same 5 minutes | 3,171 | +0.374 | +0.140 | 0.020 | +8.0 |
| Nasdaq 100 futures | BANKNIFTY | same 5 minutes | 3,277 | +0.220 | +0.122 | 0.015 | +7.0 |
| US 10-year yield | BANKNIFTY | opening gap | 4,728 | +0.032 | +0.095 | 0.009 | +6.6 |
| Nasdaq 100 futures | NIFTY | same 5 minutes | 3,281 | +0.174 | +0.114 | 0.013 | +6.6 |
| Brent crude | NIFTY | opening gap | 4,713 | +0.021 | +0.087 | 0.008 | +6.0 |
| Brent crude | BANKNIFTY | opening gap | 4,728 | +0.031 | +0.084 | 0.007 | +5.8 |
| Euro Stoxx 50 | BANKNIFTY | same 5 minutes | 1,570 | +0.079 | +0.136 | 0.019 | +5.5 |
| DAX | BANKNIFTY | same 5 minutes | 1,572 | +0.081 | +0.134 | 0.018 | +5.3 |
| Euro Stoxx 50 | NIFTY | same 5 minutes | 1,577 | +0.062 | +0.120 | 0.014 | +4.8 |
| DAX | NIFTY | same 5 minutes | 1,579 | +0.063 | +0.118 | 0.014 | +4.7 |
| US 10-year yield | NIFTY | opening gap | 4,713 | +0.014 | +0.065 | 0.004 | +4.5 |
| Brent crude | BANKNIFTY | same 5 minutes | 3,126 | -0.037 | -0.075 | 0.006 | -4.2 |
| Brent crude | NIFTY | same 5 minutes | 3,129 | -0.031 | -0.074 | 0.006 | -4.2 |
| Gold | NIFTY | opening gap | 4,713 | +0.030 | +0.059 | 0.004 | +4.1 |
| Gold | BANKNIFTY | same 5 minutes | 3,263 | +0.114 | +0.071 | 0.005 | +4.1 |
| FTSE 100 | NIFTY | same 5 minutes | 1,577 | +0.061 | +0.096 | 0.009 | +3.8 |
| FTSE 100 | BANKNIFTY | same 5 minutes | 1,570 | +0.064 | +0.089 | 0.008 | +3.5 |
| Gold | NIFTY | same 5 minutes | 3,267 | +0.076 | +0.056 | 0.003 | +3.2 |
| Nikkei 225 | NIFTY | opening gap | 4,713 | +0.015 | +0.039 | 0.001 | +2.7 |
| US dollar index | BANKNIFTY | same 5 minutes | 3,234 | -0.303 | -0.046 | 0.002 | -2.6 |
| US dollar index | NIFTY | same 5 minutes | 3,237 | -0.237 | -0.042 | 0.002 | -2.4 |
| Nikkei 225 | BANKNIFTY | same 5 minutes | 1,776 | +0.084 | +0.055 | 0.003 | +2.3 |
| Gold | BANKNIFTY | opening gap | 4,728 | +0.023 | +0.031 | 0.001 | +2.1 |
| Kospi | BANKNIFTY | same 5 minutes | 1,479 | +0.044 | +0.054 | 0.003 | +2.1 |
| Hang Seng | BANKNIFTY | opening gap | 4,728 | +0.017 | +0.029 | 0.001 | +2.0 |
| Nikkei 225 | NIFTY | same 5 minutes | 1,776 | +0.059 | +0.046 | 0.002 | +1.9 |
| Shanghai Composite | BANKNIFTY | opening gap | 4,728 | -0.017 | -0.028 | 0.001 | -1.9 |
| Hang Seng | NIFTY | opening gap | 4,713 | +0.008 | +0.022 | 0.000 | +1.5 |
| Kospi | NIFTY | same 5 minutes | 1,475 | +0.027 | +0.038 | 0.001 | +1.5 |
| USD/INR | BANKNIFTY | opening gap | 4,728 | -0.036 | -0.020 | 0.000 | -1.4 |
| Shanghai Composite | NIFTY | same 5 minutes | 1,311 | -0.017 | -0.036 | 0.001 | -1.3 |
| USD/INR | NIFTY | same 5 minutes | 3,735 | -0.084 | -0.021 | 0.000 | -1.3 |
| Hang Seng | BANKNIFTY | same 5 minutes | 2,305 | +0.042 | +0.021 | 0.000 | +1.0 |
| USD/INR | BANKNIFTY | same 5 minutes | 3,731 | -0.076 | -0.016 | 0.000 | -1.0 |
| USD/INR | NIFTY | opening gap | 4,713 | -0.009 | -0.007 | 0.000 | -0.5 |
| Hang Seng | NIFTY | same 5 minutes | 2,298 | +0.016 | +0.010 | 0.000 | +0.5 |
| Nikkei 225 | BANKNIFTY | opening gap | 4,728 | +0.004 | +0.007 | 0.000 | +0.5 |
| Kospi | BANKNIFTY | opening gap | 4,728 | -0.004 | -0.006 | 0.000 | -0.4 |
| Shanghai Composite | NIFTY | opening gap | 4,713 | -0.002 | -0.005 | 0.000 | -0.3 |
| Kospi | NIFTY | opening gap | 4,713 | -0.002 | -0.005 | 0.000 | -0.3 |
| Shanghai Composite | BANKNIFTY | same 5 minutes | 1,315 | -0.003 | -0.006 | 0.000 | -0.2 |

## Verdict

Survived discovery, rolling validation, false-discovery control and the cost hurdle; the paper desk forward-tests them:
- **D1 NIFTY**: Intraday drift: long from the open to the close, every day. Trade **the opposite side** (the effect is negative): 14.1 pts/trade vs 4.2 pts of costs (t -3.34, rolling validation -4.3 bps). Per-trade σ 299 pts, so one lot of a 0.35Δ option is a half-Kelly bet only on an account of about ₹411,856; smaller accounts are over-betting it.


Experiment record: 79debf01a5664c1991a91d9e375fd711 · 22454dc129c0d9827e67e69f54a845ab7d857ea252fe2297bc4761b995c1af30
