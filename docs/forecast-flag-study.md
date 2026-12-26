# Warn or withhold? A change flag on 28-day forecast ranges

Script `experiments/forecast_flag_study.py`, results `docs/results/forecast_flag_development.json`, tests `tests/test_forecast_flag_study.py`.
**Synthetic development data only (seeds 9211-9213), the same forecast and ranges as [long-range-recalibration-study.md](long-range-recalibration-study.md). Report only:
nothing in the application changes.**

## Question
The range study found 28-day ranges weakest just after demand rises. If the application could tell which forecasts those are, it might withhold them or mark them.
The test is one simple flag computable on the day of the forecast: mean demand over the last 28 days at least 1.5 times (or 2 times) the mean over the 182 days before.
Both ratios were set before the first run; neither is selected.

## Result (frozen ranges, ratio 1.5; the results file also has ratio 2 and the adaptive range)
| Demand | Forecasts flagged | Coverage, flagged | Coverage, not flagged | Share of all misses that are flagged | Share of units above the range that are flagged |
|---|---|---|---|---|---|
| Unchanged | 12 % | 71 % | 84 % | 20 % | 1 % |
| Step up ×2.5 | 44 % | 71 % | 61 % | 37 % | 26 % |
| Gradual rise | 30 % | 74 % | 74 % | 30 % | 4 % |
| Seasonal | 24 % | 85 % | 78 % | 18 % | 23 % |
| Step down | 5 % | 61 % | 85 % | 12 % | 0 % |
| Sales limited by stock | 9 % | 76 % | 73 % | 8 % | 0 % |

## Reading
* **Withholding flagged forecasts would be worse than showing them.** After a step up the flagged forecasts are covered *better* (71 %) than the ones that would remain
  (61 %). The flag fires once demand has visibly risen, by which time the forecast has begun to follow; the weakest forecasts are those made before the rise shows.
* **As a warning it misses most of the problem.** At ratio 1.5 it marks 37 % of the misses after a step up and 26 % of the units above the range, while marking one
  forecast in eight on unchanged demand. At ratio 2 it marks less of both (see the results file).
* A flagged forecast on unchanged or falling demand is less well covered than others, so the flag is not meaningless; it is just not a detector of the case that matters.

## Recommendation
Neither withhold nor add this item-level warning. Say plainly, wherever a 28-day range is used, that it can be well short after demand rises and that nothing tested
here detects this in advance. The application's pages show a 7-day horizon by default, which this study does not cover.

## Limits
One flag, two thresholds, one stylised generator written by the same project, overlapping windows. A different detector might do better; none was searched for,
because choosing among detectors on these seeds would not be evidence.
