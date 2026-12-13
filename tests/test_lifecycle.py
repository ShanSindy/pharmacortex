import json

import numpy as np
import pandas as pd
import pytest

from pharmacortex import lifecycle
from pharmacortex.synth import generate

DAYS = 730


@pytest.fixture(scope="module")
def small():
    return [generate(seed=s, n_meds=6, days=DAYS, slow_movers=1) for s in (1, 2)]


def test_selection_ignores_the_test_window(small):
    base = lifecycle.train_router(small, [1, 2])
    tampered = []
    for ds in small:
        d = generate(seed=int(ds.truth["seed"]), n_meds=6, days=DAYS, slow_movers=1)
        cut = pd.Timestamp("2025-01-01") + pd.Timedelta(days=int(DAYS * 0.85))
        d.demand.loc[d.demand.date >= cut, "demanded"] = np.random.default_rng(0).integers(0, 500, int((d.demand.date >= cut).sum()))
        tampered.append(d)
    other = lifecycle.train_router(tampered, [1, 2])
    assert other["fingerprint"] == base["fingerprint"]                  # routes + interval quantiles unchanged
    assert other["metrics"]["test_WAPE"] != base["metrics"]["test_WAPE"]  # but the reported test metric did change


def test_config_is_plain_json_and_roundtrips(small):
    cfg = lifecycle.train_router(small, [1, 2])
    assert lifecycle.load_config(json.dumps(cfg))["fingerprint"] == cfg["fingerprint"]
    assert all(r["z_lo"] < r["z_hi"] for r in cfg["routes"].values())


@pytest.mark.parametrize("bad", ['{"schema": "other"}', '{"schema": "pharmacortex.router/v1", "routes": {"x": {"method": "__import__(os)"}}, "fallback": {"method": "ma28"}}'])
def test_load_rejects_unsupported_or_unknown_methods(bad):
    with pytest.raises(ValueError):
        lifecycle.load_config(bad)
