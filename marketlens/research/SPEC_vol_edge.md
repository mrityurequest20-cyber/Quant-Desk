# Study spec: sharper odds and a second opinion on volatility

Written 6 Dec 2026, before any result was seen. Changes after this commit are listed at the end with a reason.

## Questions

**A. Conditional odds.** The Lens shows how often the price ended inside the at-the-money straddle range
(F ± straddle) by expiry, using the rate for the next expiry's days-to-go bucket. Do today's conditions sharpen
that rate out of sample?

**B. A second opinion on volatility.** Does a forecast built from recent price ranges (HAR, Corsi 2009) add to the
options' own implied vol as a forecast of how much the price will actually move?

## Data

The public warehouse (NSE/BSE end-of-day files), 2019-01-01 to the latest day. All 7 indices and 20 stocks in
`marketlens/universe.py`. Option curves from `engine.vol.expiry_table` (the app's own), spot from `Warehouse.spot`,
split-adjusted, stocks' corporate-action windows dropped, as in `engine.build.analyse`.

**Split.** Fit on dates before 2024-01-01. Test on 2024-01-01 onwards. Nothing in the test period is used to fit
anything, including percentile ranks (trailing windows only).

## A: odds

Row = (symbol, date), the front expiry with at least 1 day to go (as `move_scorecard`). Outcome `inside` =
|S(expiry) − S(date)| / S(date) ≤ straddle / F.

- **Baseline (what the app shows now):** the inside rate per symbol and days bucket (1-3, 4-8, 9-20, 21-45),
  fitted on train.
- **Model:** logistic regression, fitted on train, per group (indices pooled, stocks pooled), on: the baseline's
  log-odds as an offset, plus
  1. IV rank: 30-day IV's percentile in its trailing 252 sessions,
  2. event before expiry: stocks, a results date (`data/results_events.csv`); indices, an RBI policy, Union Budget or
     election result date (`macro_events`),
  3. India VIX rank (trailing 252),
  4. log(priced move / HAR-forecast move to expiry), from B.
- **Score:** Brier score on test. Skill = 1 − Brier(model) / Brier(baseline).
- **Uncertainty:** windows overlap (consecutive days share an expiry), so the 90% interval comes from a bootstrap that
  resamples whole expiries (2,000 draws).

**Pass (per group):** skill ≥ 0.01 **and** the 90% interval's lower end > 0 **and** a calibration slope (logit of
outcome on the model's logit, test) between 0.7 and 1.3.

## B: volatility

Row = (symbol, date). Target: realised vol over the next 21 sessions, close-to-close, annualised (√252).

- **IV:** log RV₂₁ = a + b · log IV30 (fitted on train, so the clock convention and the average premium are
  absorbed).
- **HAR:** log RV₂₁ = a + b₁ log v₁ + b₅ log v₅ + b₂₂ log v₂₂, where v_k is the mean daily variance over the last
  k sessions (Parkinson high-low where highs and lows exist, squared close-to-close return otherwise).
- **Both:** HAR terms + log IV30.
- **Score:** QLIKE on variance (Patton 2011), test period.
- **Test:** the daily loss difference (IV − Both), averaged across symbols per date, Newey-West t-stat with 21 lags.

**Pass (per group):** Both's QLIKE at least 3% below IV's **and** Newey-West t ≥ 2.

## What reaches the app

Only what passes. A: the Lens dots use the model's rate, with no new panel. B: one line next to the IV
("options price X% a year; recent moves say about Y%"), and the ratio feeds A. A failing study is reported as such and
nothing changes on screen.

## Not in scope

Direction. News (tested 4 Dec 2026: no skill). Instruments outside the universe.

## Changes after the spec

- 6 Dec 2026, after the first run: the A baseline in the first code shrank small (instrument, bucket) cells
  towards the bucket's pooled train rate. Index fronts more than 8 days out are rare before 2024 (NIFTY: 14 and 9
  cases), all inside, so the pooled rate for those buckets was 1.0 and the baseline said "certain". That is not what
  the app shows: the Lens uses a bucket only with >= 100 cases and otherwise the instrument's all-horizon rate. The
  baseline now does exactly that, as this spec says ("what the app shows now"). Model, features and pass bars are
  unchanged. The first run's numbers (indices skill −0.0056, stocks −0.0014, both fail) are kept in the results
  note.
- 6 Dec 2026, from review (Graphify): the baseline was fitted only on train rows that have every model feature, so a
  feature's gaps changed the app's own rate. It is now fitted on every train row, as the app's rate is; the model
  and the scoring still use the feature-complete rows, the same rows for both. Verdict unchanged (indices −0.63%,
  stocks −0.05%).
