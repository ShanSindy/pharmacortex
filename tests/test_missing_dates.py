"""Dates with no demand record are unknown, not absent: the forecast input is a complete daily calendar, and a recommendation built on a gappy window says so."""
import dataclasses

import numpy as np
import pandas as pd

from pharmacortex import forecast as fc
from pharmacortex import forecast_methods as fm
from pharmacortex.reco_explain import explain
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate

AS_OF = pd.Timestamp("2025-01-01") + pd.Timedelta(days=300)


def test_complete_data_keeps_its_values_and_dates():
    ds = generate(seed=11, n_meds=3, days=120, slow_movers=1)
    W = fc.wide_demand(ds.demand)
    assert len(W) == 120 and W.index.is_monotonic_increasing and not W.isna().any().any()
    assert (W.index[1:] - W.index[:-1] == pd.Timedelta(days=1)).all()


def test_a_date_missing_for_every_series_becomes_a_nan_row():
    ds = generate(seed=11, n_meds=3, days=120, slow_movers=1)
    gone = ds.demand.date.unique()[50:53]
    W = fc.wide_demand(ds.demand[~ds.demand.date.isin(gone)])
    assert len(W) == 120 and W.loc[gone].isna().all().all() and W.drop(gone).notna().all().all()


def test_rolling_windows_count_days_not_rows():
    ds = generate(seed=11, n_meds=3, days=120, slow_movers=1)
    full = fc.wide_demand(ds.demand)
    gap = fc.wide_demand(ds.demand[~ds.demand.date.isin(ds.demand.date.unique()[100:110])])
    last_full = fm.moving_average(full, 7, 28).iloc[-1]
    last_gap = fm.moving_average(gap, 7, 28).iloc[-1]
    assert gap.index[-1] == full.index[-1] and np.isfinite(last_gap).all()
    assert (abs(last_gap - last_full) < 3).all()                 # same calendar window, minus the unknown days; not a window pulled back by 10 days


def test_a_single_day_frame_is_returned_as_is():
    one = pd.DataFrame({"date": [pd.Timestamp("2025-01-01")], "location_id": ["L"], "med_id": ["M"], "demanded": [3], "dispensed": [3]})
    assert len(fc.wide_demand(one)) == 1


def _snap(ds, drop_days):
    keep = ~((ds.demand.date > AS_OF - pd.Timedelta(days=drop_days)) & (ds.demand.date.dt.day_of_week.isin([2, 3])) & (ds.demand.date <= AS_OF))
    return Snapshot(dataclasses.replace(ds, demand=ds.demand[keep]), AS_OF)


def test_the_explanation_flags_a_trailing_window_that_reaches_back_over_unrecorded_days():
    ds = generate(seed=11, n_meds=3, days=400, slow_movers=1)
    complete = explain(Snapshot(ds, AS_OF), "LOC-A", "MED-001")["explanation"]
    gappy = explain(_snap(ds, 60), "LOC-A", "MED-001")["explanation"]
    assert not any("calendar days" in m["detail"] for m in complete["missing_information"])
    assert any("calendar days" in m["detail"] and "not treated as zero" in m["detail"] for m in gappy["missing_information"])


def test_forecast_history_marks_an_unrecorded_recent_date_as_null_not_a_crash_or_zero(client, tokens, monkeypatch):
    import json

    import pandas as pd

    from pharmacortex.api import db, services
    with db.session() as s:
        services.STATE.refresh(s)
    W = services.STATE.W
    key = W.columns[0]
    gap = W.index[-3]
    W2 = W.copy().astype(float)
    W2.loc[gap, :] = float("nan")                    # a date with no record for any series
    monkeypatch.setattr(services.STATE, "_W", W2)
    r = client.get(f"/forecast/{key[0]}/{key[1]}", headers=tokens["vera"])
    assert r.status_code == 200, r.text
    hist = {h["date"]: h["units"] for h in r.json()["history"]}
    assert hist[str(gap.date())] is None             # unknown, not 0
    assert all(v is not None for d, v in hist.items() if d != str(gap.date()))
    json.loads(r.text)                               # strict JSON: no NaN literal
    assert pd.isna(W2.loc[gap]).all()
