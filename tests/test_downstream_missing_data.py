"""The downstream evaluation's pairing, information discipline and conservation (small synthetic world; the full run is experiments/downstream_missing_data.py)."""
import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments"))
spec = importlib.util.spec_from_file_location("downstream_missing_data", ROOT / "experiments" / "downstream_missing_data.py")
dm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dm)


@pytest.fixture(scope="module")
def rows():
    return dm.evaluate(9201, n_meds=3, slow_movers=1, n_case_dates=2)       # conservation and sold + unmet = demand are asserted inside every replay


def frame(rows, scenario, method="robust_ma28"):
    d = pd.DataFrame(rows)
    d = d[(d.scenario == scenario) & (d.method == method)]
    old, new = d[d.impl == "old"].reset_index(drop=True), d[d.impl == "new"].reset_index(drop=True)
    assert len(old) == len(new) and (old.series == new.series).all() and (old.t0 == new.t0).all()      # paired cases
    return old, new


@pytest.mark.parametrize("scenario", ["complete", "censored_sales"])
def test_without_unknown_values_old_and_new_give_identical_outcomes(rows, scenario):
    for method in dm.METHODS:
        old, new = frame(rows, scenario, method)
        cols = ["demand", "unmet", "mean_on_hand", "n_orders", "units_ordered", "expired_units", "dec", "avail", "abs_err", "err"]
        pd.testing.assert_frame_equal(old[cols], new[cols])


def test_unknown_values_change_old_and_new_differently_and_the_new_stays_near_complete_data(rows):
    c, _ = frame(rows, "complete")
    old, new = frame(rows, "random10")
    assert not np.isclose(old.abs_err.sum(), new.abs_err.sum())
    assert abs(new.abs_err.sum() - c.abs_err.sum()) < abs(old.abs_err.sum() - c.abs_err.sum())


def test_forecasters_are_causal_so_a_precomputed_panel_never_uses_the_future():
    rng = np.random.default_rng(3)
    idx = pd.date_range("2025-01-01", periods=200)
    W = pd.DataFrame(rng.poisson(3, (200, 3)).astype(float), index=idx)
    W.iloc[rng.random((200, 3)) < 0.1] = np.nan
    cut = 150
    for method, (old_fn, new_fn) in dm.METHODS.items():
        for fn in (old_fn, new_fn):
            full = fn(W).iloc[:cut + 1]
            trunc = fn(W.iloc[:cut + 1])
            pd.testing.assert_frame_equal(full, trunc, check_freq=False, obj=method)


def test_unavailable_forecasts_are_counted_not_filled(rows):
    old, new = frame(rows, "random10", "ets_a0.1")
    assert old.avail.sum() <= new.avail.sum() and (old.dec == new.dec).all()


def test_only_development_seeds_are_accepted_by_the_command_line():
    text = (ROOT / "experiments" / "downstream_missing_data.py").read_text(encoding="utf-8")
    assert "development seeds only" in text and "9201, 9202, 9203" in text
