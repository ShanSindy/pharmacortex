# Warn or withhold? A change flag on 28-day forecast ranges

Script `experiments/forecast_flag_study.py`, results `docs/results/forecast_flag_development.json`, tests `tests/test_forecast_flag_study.py`.
**Synthetic development data only (seeds 9211-9213), the same forecast and ranges as [long-range-recalibration-study.md](long-range-recalibration-study.md). Report only:
nothing in the application changes.**

## Question
The range study found 28-day ranges weakest just after demand rises. If the application could tell which forecasts those are, it might withhold them or mark them.
The test is one simple flag computable on the day of the forecast: mean demand over the last 28 days at least 1.5 times (or 2 times) the mean over the 182 days before.

## Result (frozen ranges, ratio 1.5, all forecast dates; the results file also has ratio 2, the adaptive range, intervals and timing)
A flag that marked forecasts at random would catch the same share of misses as the share it flags. **Compare each catch column with "Forecasts flagged".**
A *shortage miss* is demand above the range. Each scenario includes the forecasts made before its change.

| Demand | Forecasts flagged | Share of all misses that are flagged | Share of shortage misses that are flagged | Coverage, flagged | Coverage, not flagged | Flagged: demand above / below the range |
|---|---|---|---|---|---|---|
| Unchanged | 12 % | 20 % | 1 % | 71 % | 84 % | 1 % / 28 % |
| Step up ×2.5 scenario | 44 % | 37 % | 24 % | 71 % | 61 % | 14 % / 15 % |
| Gradual rise | 30 % | 30 % | 5 % | 74 % | 74 % | 2 % / 23 % |
| Seasonal | 24 % | 18 % | 15 % | 85 % | 78 % | 12 % / 3 % |
| Step down scenario | 5 % | 13 % | 0 % | 61 % | 85 % | 0 % / 39 % |
| Sales limited by stock | 9 % | 8 % | 1 % | 76 % | 73 % | 3 % / 21 % |

Only the 1,607 step-up forecasts made after the step: 65 % flagged, 52 % of misses flagged, 36 % of shortage misses flagged.

95 % intervals, from resampling whole series, for "share caught minus share flagged":
* shortage misses: below zero in every pattern, at both ratios and with both ranges (step up −24 to −17 points; after the step −34 to −24);
* all misses: step up −11 to −4, seasonal −10 to −3, gradual rise and stock-limited include zero, unchanged +4 to +12, step down +4 to +10.

## Reading
* **As a shortage warning it fails.** In every demand pattern it catches a smaller share of shortage misses than a random flag of the same size would. This counts misses, not units short: by units the seasonal pattern is about level with random (23 % against 24 %), while step up stays worse (26 % against 44 %). Where the flag catches no shortage miss at all, the interval is below zero by construction and says little; the step-up, gradual-rise and seasonal cases carry the result.
* **Where it beats random on all misses, the extra ones are over-forecasts.** On unchanged and step-down demand nearly all flagged misses are demand coming in *below*
  the range: a run of high demand had pushed the forecast up. A "may run short" warning there would point the wrong way.
* **Withholding depends on the demand pattern, and does not help with shortage.** In the step-up and seasonal scenarios the flagged forecasts are covered *better* than
  the rest (71 % against 61 % for step up), so withholding them would leave the worse ones. On unchanged and step-down demand they are covered worse, but removing them
  raises the coverage of what remains only from 82 % to 84 % and from 84 % to 85 %, by withholding over-forecasts, when both are already above the nominal 80 %. A
  stricter flag (ratio 2) on a gradual rise also selects worse-covered forecasts (60 % against 76 %), again mostly over-forecasts (36 % below the range, 3 % above).
* **After a step up, the weakest forecasts are those made after the change that the flag has not caught.** In the first four weeks after it, unflagged forecasts are covered
  32 % of the time (198 forecasts; flagged 70 %), and 41 % of forecasts are left unflagged. From eight weeks on 45 % are left unflagged again, as the longer average
  absorbs the new level. These timing figures are descriptive, without intervals. Flagged forecasts stay near 70 %, below the nominal 80 %. A forecast made before the
  change whose window reaches past it cannot be flagged from past demand: the simulated change gives no warning.

## Recommendation
Do not add this item-level warning, and do not withhold forecasts on it. Wherever a 28-day range is used, say that it can be well short after demand rises, can be too
high after a run of high demand, and that the one flag tested does not detect the first in advance. The application's pages show a 7-day horizon by default, which this
study does not cover.

## Limits
One flag, two thresholds, one stylised generator written by the same project, 120 series, overlapping windows. A different detector might do better; none was searched for,
because choosing among detectors on these seeds would not be evidence. The intervals resample series only: the three seeds and each seed's
fitted range widths are held fixed. There are many of them (every pattern, ratio and range), none adjusted for multiplicity, and the patterns are built from the same
base series, so they are not independent confirmations. The two thresholds were chosen before the first run and neither is preferred here, but the
repository history cannot show that: script, results and this document first arrived together. The split by direction and timing was added after an independent review.
