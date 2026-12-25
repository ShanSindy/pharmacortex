"""Report-only study of the fallback forecaster's interval: scoring, leakage and missing-data rules."""
import numpy as np
import pandas as pd
import pytest
from evals import interval_calibration as ic

from pharmacortex.synth import generate


def test_interval_score_is_width_plus_a_penalty_for_misses():
    y, lo, hi = np.array([5.0, 0.0, 12.0]), np.array([2.0, 2.0, 2.0]), np.array([8.0, 8.0, 8.0])
    assert ic.interval_score(y, lo, hi, alpha=0.2) == pytest.approx((6 + (6 + 10 * 2) + (6 + 10 * 4)) / 3)


@pytest.fixture(scope="module")
def ds():
    return generate(seed=5, n_meds=6, days=420, slow_movers=2)


def test_fitted_quantiles_never_see_the_evaluation_period(ds):
    cut = pd.Timestamp(ds.demand.date.min()) + pd.Timedelta(days=300)
    later = ds.demand.copy()
    later.loc[later.date >= cut, "demanded"] *= 7
    a = ic.residuals(ds.demand, 7)
    b = ic.residuals(later, 7)
    assert ic.fit(a[a.target_end < cut]) == ic.fit(b[b.target_end < cut])


def test_a_target_with_an_unrecorded_day_is_dropped_not_read_as_zero(ds):
    holes = ds.demand.copy()
    first = holes[["location_id", "med_id"]].iloc[0]
    day = holes.date.min() + pd.Timedelta(days=100)
    holes = holes[~((holes.location_id == first.location_id) & (holes.med_id == first.med_id) & (holes.date == day))]
    assert len(ic.residuals(holes, 7)) < len(ic.residuals(ds.demand, 7))


def test_the_report_lists_every_candidate_with_sample_sizes_and_changes_nothing(ds):
    before = ds.demand.copy()
    r = ic.study({5: ds}, horizons=(7,))
    rows = r["horizons"]["7"]["overall"]
    assert set(rows) == {"current_fixed", "pooled_quantiles", "by_intermittence", "by_class"}
    assert all(v["n"] > 0 and 0 <= v["coverage"] <= 1 and v["mean_width"] > 0 for v in rows.values())
    pd.testing.assert_frame_equal(before, ds.demand)
