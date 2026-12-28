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
    # a miss above the range is a shortage, one below is an over-forecast; a warning must not confuse them
    assert got["above_flagged"] == 1.0 and got["below_flagged"] == 0.0 and got["above_unflagged"] == 0.0 and got["below_unflagged"] == 0.0


def test_shortages_are_counted_apart_from_over_forecasts():
    low, high = np.full((4, 1), 5.0), np.full((4, 1), 10.0)
    actual = np.array([[20.0], [20.0], [1.0], [7.0]])          # two shortages, one over-forecast, one inside
    got = study.split(low, high, actual, np.array([[True], [False], [True], [False]]))
    assert got["shortage_misses_in_flagged_share"] == 0.5 and got["misses_in_flagged_share"] == round(2 / 3, 4)


def test_one_series_alone_gives_no_spread_because_whole_series_are_resampled():
    low, high = np.zeros((6, 1)), np.full((6, 1), 10.0)
    actual = np.array([[5.0], [15.0], [5.0], [15.0], [5.0], [5.0]])
    flag = np.array([[True], [True], [False], [False], [False], [False]])
    got = study.intervals(low, high, actual, flag)
    for lo, hi in got.values():
        assert lo == hi                                         # resampling single forecasts would spread these


def test_intervals_resample_whole_series_and_are_reproducible():
    low, high = np.zeros((3, 4)), np.full((3, 4), 10.0)
    actual = np.tile(np.array([5.0, 15.0, 5.0, 15.0]), (3, 1))
    flag = np.tile(np.array([True, True, False, False]), (3, 1))
    got = study.intervals(low, high, actual, flag)
    assert got == study.intervals(low, high, actual, flag)
    for name in ("coverage_difference", "catch_minus_flagged_share", "shortage_catch_minus_flagged_share"):
        lo, hi = got[name]
        assert -1.0 <= lo <= hi <= 1.0
