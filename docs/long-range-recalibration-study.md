# Can 28-day ranges be recalibrated as outcomes arrive?

Script `experiments/long_range_recalibration_study.py`, results `docs/results/long_range_recalibration_development.json`, tests
`tests/test_long_range_recalibration_study.py`. **Synthetic development data only (seeds 9211-9213, the generator of [demand-change-study.md](demand-change-study.md)).
Report only: nothing is selected or promoted and no policy changes.** 3 seeds of 40 sparse series, weekly forecasts made on days 548-695. The frozen range uses forecasts made up to day 520, whose outcomes were known by day 548.
The served fallback forecast is unchanged; only the 80 % range around its 28-day total differs. A range made on day t uses only residuals whose 28 days had passed.

* **Frozen:** quantiles of residuals before day 548, never updated.
* **Expanding / recent:** quantiles of all resolved residuals, or of the last 182 days of them.
* **Adaptive:** expanding residuals, with the requested level nudged after each resolved week according to the share of series missed (step 0.05, not tuned).

| Demand | Range | Covers | Width (units) | Interval score (lower is better) | Short at upper end | Excess at upper end |
|---|---|---|---|---|---|---|
| Unchanged | frozen | 82 % | 23.9 | 33.8 | 0.61 | 14.8 |
| | adaptive | 81 % | 23.1 | 33.8 | 0.66 | 14.3 |
|  | expanding | 82 % | 23.7 | 33.8 | 0.62 | 14.6 |
| Step up ×2.5 | frozen | **66 %** | 30.5 | 78.2 | 4.12 | 15.1 |
| | recent | 71 % | 35.8 | 74.3 | 3.15 | 19.7 |
| | adaptive | 72 % | 36.4 | 74.4 | 3.28 | 19.0 |
|  | expanding | 67 % | 31.9 | 76.7 | 3.80 | 16.3 |
| Gradual rise | frozen | 74 % | 34.7 | 63.8 | 2.14 | 19.2 |
| | recent | 78 % | 38.9 | 62.7 | 1.60 | 22.9 |
| | adaptive | 76 % | 36.3 | 63.1 | 1.96 | 20.2 |
|  | expanding | 75 % | 35.3 | 63.5 | 2.06 | 19.6 |
| Seasonal | frozen | 80 % | 17.9 | 31.8 | 1.34 | 8.1 |
| | recent | **70 %** | 15.6 | 34.1 | 1.79 | 6.5 |
| | adaptive | 78 % | 17.4 | 31.8 | 1.39 | 7.9 |
|  | expanding | 79 % | 17.7 | 31.5 | 1.32 | 8.1 |
| Sales limited by stock (scored on true demand) | frozen | 74 % | 16.6 | 31.8 | 1.31 | 8.1 |
| | recent | 74 % | 16.8 | 31.8 | 1.30 | 8.2 |
| | adaptive | 73 % | 16.4 | 32.0 | 1.35 | 8.0 |
|  | expanding | 73 % | 16.5 | 31.9 | 1.33 | 8.0 |

Step down is in the results file. Short and excess are mean units per 28-day window if the upper end were held as stock; this is an
illustration of the range, not the application's ordering policy, and ignores lead time and expiry.

## When the forecast was made decides the answer
The table above averages every forecast, including those made before the change. Step up, split by when each forecast was made (a forecast covers the 28 days after it):

| Forecast made | Forecasts | Frozen | Recent | Adaptive | Width, frozen / adaptive |
|---|---|---|---|---|---|
| Before the change | 565 | 82 % | 83 % | 82 % | 24.8 / 25.0 |
| Made before it, reaching past it | 468 | 52 % | 57 % | 55 % | 23.1 / 24.3 |
| 0 to 27 days after | 480 | 54 % | 60 % | 60 % | 30.7 / 35.1 |
| 28 to 55 days after | 476 | 68 % | 74 % | 77 % | 37.3 / 46.7 |
| 56 days or more after | 651 | 69 % | 77 % | 82 % | 35.8 / 48.3 |

## Answers
1. **Recalibration helps little where it is needed first.** Averaged over all forecasts, coverage after a step up rises from 66 % to at most 72 %. That average hides two
   things. Forecasts made just before the change or in the four weeks after it cover only 52 % to 60 % with any method: the change could not be
   foreseen, the forecast's own trailing average is still catching up, and a 28-day outcome arrives 28 days late.
   From eight weeks after the change the adaptive range covers 82 % again (frozen 69 %), at a width of 48.3 against 35.8 units.
2. **The repair is bought with width.** Over all forecasts the interval score improves by about 5 % on a step up and 1-2 % on a gradual rise, while mean excess at the
   upper end grows by up to 31 %.
3. **On unchanged demand nothing is gained**, and on seasonal demand the recent window is clearly worse (70 %): it forgets the season it is about to meet.
4. **No recalibration repairs censoring.** Coverage of true demand stays near 73-74 %, while the same ranges cover 80 to 81 % of what was recorded: they look right
   against the records because the records themselves are low. That needs a correction of the records or an explicit statement that the range describes sales, not demand.
5. **Busier items are covered worse than the average.** For the third of series with the highest base demand, the adaptive range covers 73 % on unchanged demand,
   64 % on a step up, 74 % on a step down, 65 % on a gradual rise, 71 % on seasonal demand and 63 %
   with sales limited by stock: below the nominal 80 % in every situation tested.

## Consequence
No change is proposed. Neither the expanding nor the adaptive range is materially worse than the frozen one in any situation tested; the adaptive one gains more after a
step up. Either would need confirmation on data not used to design it before being considered. Widening the ranges across the board would raise coverage by construction
and is not proposed. For anyone reading a 28-day range today, it is weakest just after demand rises, and nothing tested here warns of that in time.

## Limits
One stylised generator written by the same project; overlapping 28-day windows, so the effective sample is far smaller than the counts suggest. Discontinued and new
items, which the generator also produces, were not studied here; the [earlier study](demand-change-study.md) found much worse 28-day coverage after a discontinuation.
The questions were written before the first run and the step size was not tuned, but the history holds a single commit for both, so neither can be checked.
