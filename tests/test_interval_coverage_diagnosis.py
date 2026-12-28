"""The diagnosis separates a shift of the residuals from their spread, and never fits on the window it scores."""
import numpy as np
import pandas as pd
from evals import interval_coverage_diagnosis as d


def frame(cls, z, start="2025-01-01", series="MED-001"):
    origins = pd.date_range(start, periods=len(z), freq="7D")
    return pd.DataFrame({"origin": origins, "target_end": origins + pd.Timedelta(days=7), "z": z, "cls": cls, "seed": 1, "location_id": "LOC-A", "med_id": series})


def test_a_pure_shift_is_recovered_by_centring_and_a_wider_spread_is_not():
    rng = np.random.default_rng(0)
    train = pd.concat([frame("other", rng.normal(0, 1, 4000)), frame("respiratory", rng.normal(0, 1, 400), series="MED-002")])
    shifted = pd.concat([frame("other", rng.normal(0, 1, 400)), frame("respiratory", rng.normal(2, 1, 400), series="MED-002")])
    wide = pd.concat([frame("other", rng.normal(0, 1, 400)), frame("respiratory", rng.normal(0, 3, 400), series="MED-002")])
    a, b = d.decompose(train, shifted, "respiratory"), d.decompose(train, wide, "respiratory")
    assert a["pooled_coverage"] < 0.45 and abs(a["pooled_coverage_centred_on_test"] - 0.8) < 0.05
    assert b["pooled_coverage"] < 0.5 and b["pooled_coverage_centred_on_test"] < 0.5


def test_each_rolling_window_is_fitted_only_on_earlier_targets():
    early = frame("respiratory", [0.0] * 60, start="2024-01-01")
    late = frame("respiratory", [5.0] * 52, start="2025-03-01")
    other = frame("other", [0.0] * 120, start="2024-01-01", series="MED-002")
    blocks = d.rolling_blocks(pd.concat([early, late, other]), "respiratory")
    assert len(blocks) == 4 and blocks[0]["by_class"] == 0.0          # the first window of the shift is scored with bounds that have never seen it


def test_the_ablation_changes_only_the_named_classes_season_and_restores_the_generator():
    from pharmacortex import synth
    before = dict(synth.CLASSES)
    flat = d.without_season((11,), "respiratory")[11]
    meds = flat.catalog[flat.catalog["class"] == "respiratory"]
    assert synth.CLASSES == before and (meds.winter_amp == 0).all() and flat.catalog[flat.catalog["class"] != "respiratory"].winter_amp.abs().sum() > 0
