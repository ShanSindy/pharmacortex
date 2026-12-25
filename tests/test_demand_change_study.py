import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
import demand_change_study as study  # noqa: E402


def test_no_forecast_uses_a_later_day():
    W = pd.DataFrame(study.world(1, "seasonal")["observed"][:, :8], index=study.DATES)
    changed = W.copy()
    changed.iloc[600:] = 99.0
    before, after = study.forecasts(W, 7), study.forecasts(changed, 7)
    for name in study.METHODS:
        np.testing.assert_allclose(before[name][:600], after[name][:600], equal_nan=True, err_msg=name)
    np.testing.assert_allclose(study.dispersion(W, 7)[:600], study.dispersion(changed, 7)[:600])
    np.testing.assert_allclose(study.season_index(W)[:600], study.season_index(changed)[:600])


def test_scenarios_are_paired_and_change_only_when_they_say():
    stable, down = study.world(1, "stable"), study.world(1, "step_down")
    first = down["changed_from"]
    for i in range(study.SERIES_PER_SEED):
        np.testing.assert_array_equal(stable["demand"][:first[i], i], down["demand"][:first[i], i])
        np.testing.assert_allclose(down["mean"][first[i]:, i], 0.4 * stable["mean"][first[i]:, i])
    new = study.world(1, "new_item")
    assert np.isnan(new["observed"][0]).all()                 # before an item exists there is no record, not a zero


def test_unrecorded_and_censored_records_differ_only_where_they_should():
    w = study.world(1, "stable")
    unknown, zero = study.recorded(w, 1, "missing_unknown"), study.recorded(w, 1, "missing_as_zero")
    lost = np.isnan(unknown)
    assert 0.1 < lost.mean() < 0.2
    np.testing.assert_array_equal(zero[lost], 0)
    np.testing.assert_array_equal(unknown[~lost], w["demand"][~lost])
    sales, excluded = study.recorded(w, 1, "censored_as_demand"), study.recorded(w, 1, "censored_excluded")
    short = sales < w["demand"]
    assert short.any() and (sales <= w["demand"]).all()
    np.testing.assert_array_equal(np.isnan(excluded), short)


def test_a_sample_of_the_committed_results_is_reproduced():
    """One scenario, recomputed; the whole study takes about a minute and is not repeated here."""
    stored = json.loads((ROOT / "docs" / "results" / "demand_change_development.json").read_text(encoding="utf-8"))
    fresh = study.study(scenarios=("step_down",), records=())
    for method in ("served_fallback", "sba_a0.03", "tsb_a0.1"):
        a, b = stored["scenarios"]["step_down"]["7"][method]["all"], fresh["scenarios"]["step_down"]["7"][method]["all"]
        assert a["relative_rmse_from_true_mean"] == pytest.approx(b["relative_rmse_from_true_mean"], abs=0.002), method


def test_dropping_short_days_selects_on_the_demand_being_estimated():
    """Why leaving stockout days out lowers the estimate: the rule keeps a day or drops it according to that day's demand."""
    w = study.world(1, "stable")
    opening = study.opening_stock(w)
    short, empty = w["demand"] > opening, opening == 0
    assert w["demand"][short].mean() > 3 * w["demand"].mean()
    assert (empty & ~short).any() and (w["demand"][empty & ~short] == 0).all()      # an empty-shelf day survives only if nothing was asked for
    by_shelf = study.recorded(w, 1, "censored_empty_shelf_excluded")
    np.testing.assert_array_equal(np.isnan(by_shelf), empty)                        # decided by the stock state, not by the day's demand
    d = study.censoring_diagnosis()
    assert d["true_demand_on_days_dropped_as_short"] > d["true_demand_all_days"] > d["true_demand_on_days_kept"]
    assert d["true_demand_kept_on_empty_shelf_days"] == 0


def test_planning_on_the_mean_lead_time_uses_the_mean_not_a_rounded_one():
    assert study.LEADS @ study.LEAD_P == pytest.approx(3.45)
    assert study.mean_lead_cover() == pytest.approx(study.REVIEW + 3.45 - 1)


def test_new_item_methods_are_also_compared_on_the_rows_they_all_forecast():
    out = study.new_item_common_rows()
    assert out["rows"] > 0 and out["relative_rmse_from_true_mean"]["sba_a0.03"] > out["relative_rmse_from_true_mean"]["history_mean"]
    stored = json.loads((ROOT / "docs" / "results" / "demand_change_development.json").read_text(encoding="utf-8"))
    kept = stored["new_item_common_rows"]
    assert kept["rows"] == out["rows"] and kept["relative_rmse_from_true_mean"] == pytest.approx(out["relative_rmse_from_true_mean"], abs=0.002)
