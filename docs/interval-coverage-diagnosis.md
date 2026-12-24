# Why recalibration hurts the respiratory class (development diagnosis, report only)

Follows [interval-calibration-study.md](interval-calibration-study.md). Script `evals/interval_coverage_diagnosis.py`, results `docs/results/interval_coverage_diagnosis.json`, same development seeds (2026, 11, 12). **Nothing in the application changed, and nothing is proposed for promotion.**

## What was observed
Standardised residual: (actual − forecast) / √forecast. Positive means demand was above the forecast.

| Respiratory, 7-day horizon | Fit window | Test window (last 180 days) | Other classes, test window |
|---|---|---|---|
| Mean residual (bias) | −0.10 | **+0.56** | +0.04 |
| Spread (standard deviation) | 0.83 | 0.76 | 0.58 |

| Coverage of an "80%" interval, pooled quantiles | 7 days | 28 days |
|---|---|---|
| Respiratory, as fitted | 0.61 | 0.33 |
| Same, centred on the test window's own mean (not achievable) | 0.70 | 0.59 |
| Respiratory, own-class quantiles | 0.74 | 0.72 |

| Quarter (7 days) | Mean residual | Fixed ±1.3 | Pooled | By class | Other classes, pooled |
|---|---|---|---|---|---|
| Dec–Mar | −0.09 | 0.96 | 0.79 | 0.90 | 0.85 |
| Mar–Jun | **−0.69** | 0.90 | 0.43 | 0.67 | 0.83 |
| Jun–Sep | +0.35 | 0.88 | 0.64 | 0.77 | 0.86 |
| Sep–Dec | **+0.69** | 0.86 | 0.58 | 0.73 | 0.83 |

At 28 days in Sep–Dec even the fixed interval covers only 0.55, and pooled quantiles 0.17. In Mar–Jun, when demand falls (mean residual −1.00), the fixed interval covers 0.70, pooled 0.18 and by class 0.62. The averages above make own-class quantiles look better than their worst quarters (0.57 and 0.62 at 28 days).

## Allergy, the other strongly seasonal class
The "other classes" column pools five classes and hides one that also has a season in the generator, with the opposite sign (winter amplitude −0.5).

| Allergy, 28 days | n | Mean residual | Fixed ±1.3 | Pooled | By class |
|---|---|---|---|---|---|
| Dec–Mar | 135 | +0.13 | 1.00 | 0.91 | 0.90 |
| Mar–Jun | 135 | **+0.60** | 0.93 | **0.67** | 0.73 |
| Jun–Sep | 135 | +0.10 | 1.00 | 0.87 | 0.88 |
| Sep–Dec | 180 | **−0.45** | 0.99 | **0.69** | **0.53** |

So the shortfall is not peculiar to respiratory, and by-class quantiles can make allergy worse than pooled ones. Antibiotic, with a weaker season, also falls to 0.68 by class in Sep–Dec at 28 days. At 7 days allergy covers 0.69–0.85 under the recalibrated intervals. The other four classes' quarters are in the results file (`rolling_quarters_by_class`). Every row rests on 135–180 observations from only 3–4 origin dates per seed, the seeds share calendar dates, and no uncertainty range is given.

## Ablation: the same generator without a respiratory season
One parameter changed: the respiratory winter amplitude set to zero (`without_season`), same seeds and windows. Random draws also differ, which moves other classes' figures slightly.

| Respiratory | 7 days: with season | 7 days: without | 28 days: with season | 28 days: without |
|---|---|---|---|---|
| Test-window mean residual | +0.56 | +0.03 | +0.97 | +0.03 |
| Fit-window spread | 0.83 | 0.55 | 1.04 | 0.35 |
| Coverage, pooled quantiles | 0.61 | **0.80** | 0.33 | **0.86** |
| Coverage, own-class quantiles | 0.74 | 0.78 | 0.72 | 0.79 |

Without the season the shortfall disappears in every quarter (pooled 0.79–0.89).

## Which explanation holds
* **The season, in this generator.** Removing it removes both the changing bias and the extra spread. "Bias" and "wider spread" are therefore two faces of the same cause here, not separate shares: centring on the test window and fitting by class each recover part of the shortfall, and those parts overlap.
* **The lag of a trailing average** is consistent with the sign of the bias (over while demand falls, under while it rises) and with the year-on-year method's much smaller bias (+0.11 against +0.56 at 7 days, +0.07 against +0.97 at 28). The quarters do not line up perfectly: at 28 days the June–September quarter has a mean residual of only −0.05 and pooled coverage of 0.47, so bias in a window's average does not explain everything (residuals of both signs inside one window also miss).
* **Small subgroup sample: not the cause** of this shortfall, since the same sample size without the season covers normally. There are still only two synthetic years and one generator, and series on a date move together.

## What this does and does not support
* Recalibrating quantiles alone cannot fix a bias that changes sign. The forecast would have to account for season first.
* The year-on-year result is **flattered by the synthetic data**, whose season repeats exactly each year. It is not evidence that the method works on real demand. It is already a candidate in the trained router, behind the promotion gate.
* The ablation shows what causes the effect **in this synthetic generator**. It says nothing about why any real demand series would be under-covered.
* The fixed interval stays. It is too wide in most classes and too narrow for respiratory at 28 days both while demand rises (0.55) and while it falls (0.70): **its overall coverage should not be read as safety for any subgroup.**
* Interval width and interval score are not reported here (the parent study has them), so the price of any coverage gain is not visible in these tables. Missing data, slow movers and zero demand are not covered here either.
* Next step, if wanted: predefine acceptance by class **and by season**, then evaluate on seeds not yet used under separate authorization. No seed is opened here.
