"""The recalibration study must not look ahead, and its scores must mean what they say."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import long_range_recalibration_study as study  # noqa: E402


def test_a_range_uses_only_outcomes_known_on_its_day():
    records, _ = study.series_of(study.change.SEEDS[0], "step_up")
    forecast = study.change.forecasts(pd.DataFrame(records, index=study.change.DATES), study.H)["served_fallback"]
    origins = list(range(study.change.TEST_FROM, study.change.DAYS - study.H, study.STEP))
    t = origins[12]
    later = records.copy()
    later[t + 1:] += 50                                        # everything after day t changes
    for method in study.METHODS:
        before = study.ranges(records, forecast, method, origins[:13])
        after = study.ranges(later, forecast, method, origins[:13])
        assert np.array_equal(before[0], after[0], equal_nan=True) and np.array_equal(before[1], after[1], equal_nan=True), method


def test_the_interval_score_charges_width_and_misses():
    low, high, actual = np.array([[1.0], [1.0]]), np.array([[3.0], [3.0]]), np.array([[2.0], [5.0]])
    got = study.score(low, high, actual)
    assert got["coverage"] == 0.5 and got["width"] == 2.0 and got["interval_score"] == 2.0 + (2 / 0.2 * 2) / 2
    assert got["short_units_at_upper"] == 1.0 and got["excess_units_at_upper"] == 0.5


def test_each_forecast_is_placed_by_when_its_28_days_fall_against_the_change():
    change = np.array([600])
    days = [571, 572, 599, 600, 627, 628, 655, 656]           # a forecast made on day t covers days t+1 to t+28
    got = [study.phase(np.array([t]), change)[0, 0] for t in days]
    assert got == ["before", "straddles", "straddles", "0-27 days after", "0-27 days after", "28-55 days after", "28-55 days after", "56+ days after"]


def test_the_splits_account_for_every_scored_forecast():
    result = study.run()
    for scenario in ("step_up", "step_down"):
        for method in study.METHODS:
            whole = result["scenarios"][scenario][method]
            assert sum(part[method]["n"] for part in result["by_timing"][scenario].values()) == whole["n"]
    assert result["busiest_third"]["stable"]["frozen"]["n"] < result["scenarios"]["stable"]["frozen"]["n"]
