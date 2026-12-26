# Warn or withhold? A change flag on 28-day forecast ranges

Script `experiments/forecast_flag_study.py`, results `docs/results/forecast_flag_development.json`, tests `tests/test_forecast_flag_study.py`.
**Synthetic development data only (seeds 9211-9213), the same forecast and ranges as [long-range-recalibration-study.md](long-range-recalibration-study.md). Report only:
nothing in the application changes.**

## Question
The range study found 28-day ranges weakest just after demand rises. If the application could tell which forecasts those are, it might withhold them or mark them.
The test is one simple flag computable on the day of the forecast: mean demand over the last 28 days at least 1.5 times (or 2 times) the mean over the 182 days before.

## Result (frozen ranges, ratio 1.5; the results file also has ratio 2, the adaptive range, intervals and timing)
A flag that marked forecasts at random would catch the same share of misses as the share it flags. **Compare the second and third columns.**

| Demand | Forecasts flagged | Share of all misses that are flagged | Coverage, flagged | Coverage, not flagged | Flagged: demand above / below the range |
|---|---|---|---|---|---|
| Unchanged | 12 % | 20 % | 71 % | 84 % | 1 % / 28 % |
| Step up ×2.5 | 44 % | 37 % | 71 % | 61 % | 14 % / 15 % |
| Gradual rise | 30 % | 30 % | 74 % | 74 % | 2 % / 23 % |
| Seasonal | 24 % | 18 % | 85 % | 78 % | 12 % / 3 % |
| Step down | 5 % | 13 % | 61 % | 85 % | 0 % / 39 % |
| Sales limited by stock | 9 % | 8 % | 76 % | 73 % | 3 % / 21 % |

95 % intervals, from resampling whole series, for "misses caught minus forecasts flagged": step up −11 to −4 points, seasonal −10 to −3, gradual rise and stock-limited
include zero, unchanged +4 to +12, step down +4 to +10.

## Reading
* **As a shortage warning it fails.** After a step up and on seasonal demand it catches *fewer* misses than a random flag of the same size; on gradual rise it is no better.
* **Where it does beat random, the misses are over-forecasts.** On unchanged and step-down demand nearly all flagged misses are demand coming in *below* the range: a run of
  high demand had pushed the forecast up. A "may run short" warning there would point the wrong way.
* **Withholding depends on the demand pattern, and does not help with shortage.** After a step up and on seasonal demand the flagged forecasts are covered *better* than
  the rest (step up 71 % against 61 %), so withholding them would leave the worse ones. On unchanged and step-down demand they are covered worse, and withholding would
  raise the coverage of what remains by removing over-forecasts. A stricter flag (ratio 2) on a gradual rise also selects worse-covered forecasts (60 % against 76 %),
  again mostly over-forecasts (36 % below the range, 3 % above).
* **After a step up, the weakest forecasts are those made after the change that the flag has not caught.** In the first four weeks after it, unflagged forecasts are covered
  32 % of the time (flagged 70 %), and the flag misses 41 % of forecasts. It misses 45 % again from eight weeks on, as the longer average absorbs the new level.
  Flagged forecasts stay near 70 %, below the nominal 80 %. A forecast made before the change whose window reaches past it cannot be flagged from past demand: the
  simulated change gives no warning.

## Recommendation
Do not add this item-level warning, and do not withhold forecasts on it. Wherever a 28-day range is used, say that it can be well short after demand rises, can be too
high after a run of high demand, and that the one flag tested does not detect the first in advance. The application's pages show a 7-day horizon by default, which this
study does not cover.

## Limits
One flag, two thresholds, one stylised generator written by the same project, 120 series, overlapping windows. A different detector might do better; none was searched for,
because choosing among detectors on these seeds would not be evidence. The two thresholds were chosen before the first run and neither is preferred here, but the
repository history cannot show that: script, results and this document first arrived together. The split by direction and timing was added after an independent review.
