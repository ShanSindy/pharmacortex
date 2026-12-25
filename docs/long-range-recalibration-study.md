# Can 28-day ranges be recalibrated as outcomes arrive?

Script `experiments/long_range_recalibration_study.py`, results `docs/results/long_range_recalibration_development.json`, tests
`tests/test_long_range_recalibration_study.py`. **Synthetic development data only (seeds 9211-9213, the generator of [demand-change-study.md](demand-change-study.md)).
Report only: nothing is selected or promoted and no policy changes.** 3 seeds of 40 sparse series, weekly origins over days 548-701 (the last with 28 days to follow).
The served fallback forecast is unchanged; only the 80 % range around its 28-day total differs. A range made on day t uses only residuals whose 28 days had passed.

* **Frozen:** quantiles of residuals before day 548, never updated.
* **Expanding / recent:** quantiles of all resolved residuals, or of the last 182 days of them.
* **Adaptive:** expanding residuals, with the requested level nudged after each resolved week according to the share of series missed (step 0.05, not tuned).

| Demand | Range | Covers | Width (units) | Interval score (lower is better) | Short at upper end | Excess at upper end |
|---|---|---|---|---|---|---|
| Unchanged | frozen | 82 % | 23.9 | 33.8 | 0.61 | 14.8 |
| | adaptive | 81 % | 23.1 | 33.8 | 0.66 | 14.3 |
| Step up ×2.5 | frozen | **66 %** | 30.5 | 78.2 | 4.12 | 15.1 |
| | recent | 71 % | 35.8 | 74.3 | 3.15 | 19.7 |
| | adaptive | 72 % | 36.4 | 74.4 | 3.28 | 19.0 |
| Gradual rise | frozen | 74 % | 34.7 | 63.8 | 2.14 | 19.2 |
| | recent | 78 % | 38.9 | 62.7 | 1.60 | 22.9 |
| | adaptive | 76 % | 36.3 | 63.1 | 1.96 | 20.2 |
| Seasonal | frozen | 80 % | 17.9 | 31.8 | 1.34 | 8.1 |
| | recent | **70 %** | 15.6 | 34.1 | 1.79 | 6.5 |
| | adaptive | 78 % | 17.4 | 31.8 | 1.39 | 7.9 |
| Sales limited by stock | frozen | 74 % | 16.6 | 31.8 | 1.31 | 8.1 |
| | recent | 74 % | 16.8 | 31.8 | 1.30 | 8.2 |
| | adaptive | 73 % | 16.4 | 32.0 | 1.35 | 8.0 |

Step down and the expanding rows are in the results file. Short and excess are mean units per 28-day window if the upper end were held as stock; this is an
illustration of the range, not the application's ordering policy, and ignores lead time and expiry.

## Answers
1. **Recalibration only partly repairs a change.** After a step up coverage rises from 66 % to at most 72 %. A 28-day outcome arrives 28 days late, so the ranges made in
   that time cannot have learned of the change.
2. **The repair is bought with width.** The interval score improves by about 5 % on a step up and 1-2 % on a gradual rise, while mean excess at the upper end grows by up
   to 30 %.
3. **On unchanged demand nothing is gained**, and on seasonal demand the recent window is clearly worse (70 %): it forgets the season it is about to meet.
4. **No recalibration repairs censoring.** Sales limited by stock leave coverage of true demand near 73-74 % however the residuals are chosen, because the records
   themselves are low. That needs a correction of the records or an explicit statement that the range describes sales, not demand.

## Consequence
No change is proposed. The adaptive range is the only alternative here that is not materially worse anywhere, and its gain is small; it would need confirmation on
data not used to design it before being considered. Widening the ranges across the board would raise coverage by construction and is not proposed.

## Limits
One stylised generator written by the same project; overlapping 28-day windows, so the effective sample is far smaller than the counts suggest; coverage is averaged over
origins before and after the change.
