"""The intermittent-demand study must not see the future, and its scores and stock simulation must be arithmetically right."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import intermittent_demand_study as study  # noqa: E402


def demand(days: int = 500, seed: int = 5) -> pd.DataFrame:
    g = np.random.default_rng(seed)
    values = g.poisson(1.0, size=(days, 3)) * (g.random((days, 3)) < 0.3)
    return pd.DataFrame(values.astype(float), index=pd.date_range("2025-01-01", periods=days), columns=list("abc"))


def test_the_target_is_the_demand_after_the_origin_and_is_unknown_if_any_day_is():
    W = demand(30)
    W.iloc[12, 0] = np.nan
    T = study.future_totals(W, 7)
    assert T.iloc[3, 1] == W.iloc[4:11, 1].sum()
    assert np.isnan(T.iloc[10, 0]) and np.isnan(T.iloc[-1, 1])


def test_no_forecast_changes_when_the_future_changes():
    W = demand()
    cut = 400
    changed = W.copy()
    changed.iloc[cut + 1:] = changed.iloc[cut + 1:] * 7 + 3
    for name, before in study.point_forecasts(W, 7).items():
        pd.testing.assert_frame_equal(before.iloc[:cut + 1], study.point_forecasts(changed, 7)[name].iloc[:cut + 1], obj=name)
    for name, levels in study.quantile_forecasts(W, 7).items():
        after = study.quantile_forecasts(changed, 7)[name]
        for q, frame in levels.items():
            pd.testing.assert_frame_equal(frame.iloc[:cut + 1], after[q].iloc[:cut + 1], obj=f"{name} {q}")


def test_quantiles_do_not_decrease_with_the_level():
    for levels in study.quantile_forecasts(demand(), 7).values():
        ordered = [levels[q].to_numpy()[100:] for q in sorted(levels)]
        assert all((hi >= lo).all() for lo, hi in zip(ordered, ordered[1:], strict=False))


def test_pinball_loss_by_hand():
    y, q = np.array([10.0, 0.0]), np.array([4.0, 4.0])
    assert np.allclose(study.pinball(y, q, 0.9), [0.9 * 6, 0.1 * 4])


def test_stock_simulation_by_hand():
    # order up to 4, reviews every 2 days, delivery after 1 day, units last 3 days
    out = study.simulate(np.array([1.0, 1, 1, 9, 0, 0, 0, 0]), np.full(8, 4.0), lead=1, review=2, shelf=3)
    assert out["demanded"] == 12 and out["served"] + out["lost"] == out["demanded"]
    assert out["received"] == out["served"] + out["expired"] + out["ending"]
    assert out["expired"] > 0 and out["lost"] > 0
