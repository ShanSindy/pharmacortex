"""The warn-or-withhold study: the flag may use only the past, and its accounting must add up."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import forecast_flag_study as study  # noqa: E402


def test_the_flag_compares_the_last_28_days_with_the_182_before_and_nothing_later():
    records = np.ones((400, 2))
    records[272:300, 1] = 3                             # the second series triples for the 28 days up to day 299
    now = study.flagged(records, [299], ratio=1.5)
    assert now.tolist() == [[False, True]]
    later = records.copy()
    later[300:] += 100
    assert np.array_equal(study.flagged(later, [299], ratio=1.5), now)


def test_shares_and_coverage_are_counted_over_scored_forecasts_only():
    low = np.zeros((4, 1))
    high = np.full((4, 1), 10.0)
    actual = np.array([[5.0], [15.0], [30.0], [np.nan]])
    flag = np.array([[False], [True], [True], [True]])
    got = study.split(low, high, actual, flag)
    assert got["flagged_share"] == round(2 / 3, 4) and got["coverage_flagged"] == 0.0 and got["coverage_unflagged"] == 1.0
    assert got["short_units_in_flagged_share"] == 1.0 and got["misses_in_flagged_share"] == 1.0
