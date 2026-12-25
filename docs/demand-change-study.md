# Sparse demand that changes, goes unrecorded or runs out

Script `experiments/demand_change_study.py`, results `docs/results/demand_change_development.json`, tests `tests/test_demand_change_study.py`. Follows
[demand-uncertainty-study.md](demand-uncertainty-study.md), whose generator was almost constant and therefore favoured long memory. **Synthetic development data only
(seeds 9211-9213, used by no other reported evaluation; 9211 also appears as a test fixture). Report only: nothing is selected or promoted and no policy changes.** The five questions were written into the script
before it ran (the history does not show this: script and first results were committed together); two things changed after first runs: the served fallback was added as a baseline, and demand is now drawn by inverse transform, because a test showed that days before a
change were not identical across situations as intended. The figures below are from the corrected generator.

A second stockout rule and a diagnosis of the first were added to Q3 after review; no earlier figure changed.

Each situation is switched on alone for 120 sparse series (same base levels and random streams across situations): daily demand is gamma-mixed Poisson with weekday
effects; changes happen at a random day in the scored window (days 548-729). Error below is the root mean squared distance of a 7-day forecast from the **true expected**
demand, divided by the average expected demand; 0 would be perfect.

## Q1. After a change in use
The first table scores **every** weekly forecast in the scored window, including those made before the change happened.

| Situation | Served fallback | 28-day | 182-day | All history | SBA 0.03 | SBA 0.1 | TSB 0.03 | TSB 0.1 |
|---|---|---|---|---|---|---|---|---|
| No change | 0.38 | 0.42 | 0.15 | **0.08** | 0.15 | 0.29 | 0.21 | 0.42 |
| Step up ×2.5 | 0.41 | 0.45 | 0.49 | 0.62 | 0.43 | 0.41 | **0.38** | 0.44 |
| Step down ×0.4 | 0.54 | 0.57 | 0.67 | 0.84 | 0.61 | **0.49** | 0.52 | 0.58 |
| Discontinued ×0.05 | 0.98 | 1.02 | 1.71 | 2.21 | 1.85 | 1.54 | 1.08 | **0.95** |
| Gradual rise | 0.33 | 0.38 | 0.24 | 0.47 | 0.23 | 0.32 | **0.22** | 0.38 |
| New item | 0.40 | 0.42 | **0.28** | **0.28** | 0.95 | 0.65 | 0.74 | 0.58 |

The same error for forecasts made **after** the change only, which is where the differences are largest:

| Situation | Served fallback | 28-day | 182-day | All history | SBA 0.03 | SBA 0.1 | TSB 0.03 | TSB 0.1 |
|---|---|---|---|---|---|---|---|---|
| Step up ×2.5 | 0.38 | 0.42 | 0.48 | 0.61 | 0.42 | 0.38 | 0.36 | 0.41 |
| Step down ×0.4 | 0.70 | 0.72 | 1.16 | 1.51 | 1.06 | 0.71 | 0.84 | 0.74 |
| Discontinued ×0.05 | 5.91 | 6.08 | 14.53 | 19.14 | 15.86 | 12.57 | 8.32 | 4.98 |
| New item | 0.40 | 0.42 | 0.28 | 0.28 | 0.84 | 0.57 | 0.74 | 0.58 |

Errors above 1 mean the forecast is wrong by more than the demand itself; after a discontinuation true demand is nearly nothing, so the ratios are very large. After a step
down the apparent advantage of SBA 0.1 disappears (0.71 against 0.70 served).

* **The long memory that wins on constant demand loses after a change.** After a discontinuation the all-history average still forecasts 18 times the true demand, SBA 0.03
  15 times, the served fallback 3 times. SBA and Croston update only when demand occurs, so they cannot notice that it stopped; TSB updates every day. After a step up
  the all-history average forecasts half the true demand, the served fallback four fifths.
* **SBA 0.03 learns a new item badly.** The tables overstate this, because methods are scored on different rows: SBA forecasts from the first demand (and forecasts zero before it, which the tables above score), the averages need
  14 records and the served fallback more. On the rows all of them forecast, the error is 0.61 for SBA 0.03 against 0.25 for the all-history average; SBA 0.1 (0.34) is
  better there than the served fallback (0.40). In the stock simulation the served fallback filled 76% of a new item's demand against 88-90% for the SBA variants and the
  pooled one; part of that gap is that a missing forecast is treated as a target of zero.
* No method is best everywhere. **This is a reason not to promote SBA** on the strength of the earlier constant-demand result.

## Q2. Seasonal sparse items
| Served | 28-day | 182-day | All history | SBA 0.03 | Season pooled over the group |
|---|---|---|---|---|---|
| 0.48 | 0.50 | 0.94 | 0.79 | 0.71 | **0.22** |

Pooling a season over all series repairs most of the error (at 28 days: 0.21 against 0.54 served) and reached the highest fill rate, 98.8% with 11.0 units on hand per
item (served 96.4% with 9.4). **This is the most favourable case possible**: every series here shares exactly one season by construction. It says the idea is worth a test
on groups that only partly share a season, not that it works on them. Elsewhere it is weak where its SBA base is weak: 0.97 for a new item and 1.70 after a discontinuation.

## Q3. Unrecorded days and stockouts
**Observed sales are not demand.** When the shelf runs short, sales record what could be supplied. The demand that was not met is not recorded anywhere, so it is unknown,
not zero. The generator knows it, which is what makes the bias below measurable.

Relative bias of the 7-day forecast on unchanged demand, with 10% of days plus a 30-day gap unrecorded, or a tight weekly top-up that runs out:

| Records | Served | 28-day | All history | SBA 0.03 |
|---|---|---|---|---|
| Unrecorded days left unknown | -2.3% | -0.2% | +0.4% | -0.7% |
| Unrecorded days written as zero | -11.8% | -9.9% | -14.0% | -17.4% |
| Stockout-day sales used as demand | -16.9% | -16.7% | -16.6% | -17.2% |
| Days where demand exceeded stock left out | **-22.7%** | -22.6% | -23.4% | -23.8% |
| Days that started with an empty shelf left out (added after the first results) | -7.4% | -7.1% | -8.7% | -9.3% |

Bias is not error. The 7-day error from the true mean under the three stockout treatments:

| Records | Served | 28-day | 182-day | All history | SBA 0.03 | SBA 0.1 | TSB 0.03 | TSB 0.1 |
|---|---|---|---|---|---|---|---|---|
| Stockout-day sales used as demand | 0.33 | 0.32 | 0.22 | 0.20 | 0.22 | 0.27 | 0.23 | 0.34 |
| Days where demand exceeded stock left out | 0.37 | 0.37 | 0.29 | 0.27 | 0.28 | 0.32 | 0.29 | 0.36 |
| Days that started with an empty shelf left out | 0.36 | 0.36 | 0.16 | 0.13 | 0.16 | 0.25 | 0.20 | 0.37 |

The shelf-based rule lowers error for the longer-memory methods (182-day, all history, SBA 0.03 and 0.1, TSB 0.03). **For the served fallback, the 28-day average and TSB 0.1 it does not**:
their error is higher than with stockout-day sales used as demand, although their bias is smaller.

* Keeping an unrecorded day unknown, as the application does, removes most of the bias that zero-filling creates.
* **Unfavorable: leaving out the days where demand exceeded stock makes the bias worse than doing nothing.**

### Why leaving those days out worsens the bias
The rule decides whether to keep a day **by looking at that day's demand**, the very quantity being estimated (`censoring_diagnosis` in the script; pooled over the three seeds):

* It drops 4.4% of days. Their true demand averages **3.93** units against **0.63** over all days, so the days kept average only **0.48**, 24% too low.
* A day is flagged only when something was asked for and could not be supplied. 8.2% of days start with an empty shelf, and **71% of them are kept**, because nothing was
  asked for on them. Every one of those kept days records zero.

So the rule removes high-demand days and keeps the zeros. Deciding instead from the stock on the shelf **before** the day's demand does not select on that day's outcome (the shelf state still depends on earlier demand and weekday), and in
this generator it cut the served method's bias to -7.4%. It is not zero: days that started with some stock and ran out are still counted at what was sold. Removing that
remainder needs a model of demand above the observed sales, which was not built here.

Two cautions. The second rule was chosen after seeing the first result, on development data only, and has not been tested on unused seeds. And it needs a record of the
stock on hand before each day; where that record is itself missing or wrong, the day's status is unknown and this result does not apply.

## Q4. Does the 80% range stay honest?
No, especially over 28 days. The range uses a spread fitted to past totals. Share of outcomes inside the central 80% range (the nine methods other than seasonal naive
as a span, seasonal naive beside it):

| Situation | 7 days | seasonal naive | 28 days | seasonal naive |
|---|---|---|---|---|
| No change | 82-88% | 65% | 64-80% | 62% |
| Step up, all origins | 69-78% | 52% | 44-59% | 35% |
| Step up, after the change | 60-75% | 47% | 30-60% | 25% |
| Step down, after the change | 87-96% | 68% | 39-76% | 39% |
| Discontinued, all origins | 75-92% | 62% | 27-64% | 27% |
| Discontinued, after the change | 69-95% | 61% | 4-71% | 9% |
| Gradual rise | 73-80% | 52% | 49-71% | 33% |
| Seasonal | 82-94% | 74% | 60-96% | 87% |
| New item | 70-79% | 76% | 44-58% | 51% |

* At 7 days on unchanged demand the range is about right or slightly wide (counts are discrete). **At 28 days, for most methods, it is too narrow even when nothing changes.**
* After a step up coverage falls well short; after a discontinuation, 28-day ranges around long averages almost never contain the outcome.
* At 7 days after a step down or discontinuation the ranges are mostly wide enough to "cover" while the forecast is far too high. **A coverage figure at or above 80% is
  not by itself evidence of a good forecast.**

## Q5. Variable lead time
Stable demand, lead time 2, 3, 4 or 9 days (mean 3.45), order-up-to at the 0.95 level:

| Planned on | Fill rate | Units on hand per item |
|---|---|---|
| Mean lead time | 96.9% | 9.5 |
| Distribution of lead time | 97.3% | 10.0 |
| Longest lead time | 99.4% | 14.5 |

Using the distribution rather than the mean gave 0.4 points more fill for 4% more stock, a small difference that three seeds cannot separate from noise.
**Correction:** an earlier draft of this study rounded the mean lead time down to 3 days, under-planning the baseline, and reported a larger advantage.

## Decision stability
On unchanged demand the weekly order-up-to level moved on average 14% from one review to the next with the served fallback, 3% with SBA 0.03 and 1% with the all-history average: the same
short memory that reacts to a change also makes targets jumpy when there is nothing to react to.

## Limits
One hand-built generator; every change is abrupt, single and of fixed size; one change per series; 120 series per situation from three seeds and no intervals, so small
differences should not be read as real; no correction for the number of comparisons; the stock simulation is stylised and is not `recommend()`; expiry uses one 150-day
shelf life; the simulation opens with a target that includes the first scored day (a one-day look-ahead, the same for every method); nothing here is evidence about real pharmacy demand.

## What would justify a next step
A change detector or a short-window/long-window switch for sparse items, and a censored-demand estimate, each with a promotion rule written beforehand and tested on unused
seeds. Neither is built.
