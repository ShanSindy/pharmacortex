"""Report-only monitoring of the served forecasts over past windows (no thresholds, no verdicts, no writes)."""
import numpy as np
import pandas as pd
import pytest

from pharmacortex import forecast as fc
from pharmacortex import monitoring
from pharmacortex.api import services
from pharmacortex.forecast_eval import forecast_with
from pharmacortex.synth import generate


@pytest.fixture(scope="module")
def ds():
    return generate(seed=5, n_meds=6, days=420, slow_movers=1)


@pytest.fixture(scope="module")
def W(ds):
    return fc.wide_demand(ds.demand)


def classes(ds):
    return ds.catalog.set_index("med_id")["class"].astype(str).to_dict()


def report(W, ds, **kw):
    return monitoring.forecast_report(W, classes(ds), services.DEFAULT_ROUTER, **kw)


def test_windows_are_consecutive_end_at_the_last_known_target_and_use_non_overlapping_origins(W, ds):
    r = report(W, ds, windows=4)
    assert len(r["windows"]) == 4
    ends = [pd.Timestamp(w["last_target_day"]) for w in r["windows"]]
    assert ends[-1] == W.index[-1] and all((b - a).days == 28 for a, b in zip(ends, ends[1:], strict=False))
    assert all(w["active"]["n"] == 4 * W.shape[1] for w in r["windows"])          # four origins per window, no missing data here


def test_the_numbers_match_an_independent_computation_with_the_served_formula(W, ds):
    r = report(W, ds, windows=2)
    cls = classes(ds)
    end = len(W) - 1
    origins = [end - 7 * k for k in range(1, 5)]                                   # the newest window
    y, p, inside = [], [], []
    for key in W.columns:
        route = services.DEFAULT_ROUTER["routes"].get(cls[key[1]], services.DEFAULT_ROUTER["fallback"])
        F = forecast_with(route["method"], W[[key]], 7)
        for t in origins:
            f = max(float(F.iloc[t, 0]), 0.0)
            actual = float(W[key].iloc[t + 1:t + 8].mean())
            sd = np.sqrt(max(f, 0.5))
            y.append(actual); p.append(f); inside.append(max(f + route["z_lo"] * sd, 0.0) <= actual <= f + route["z_hi"] * sd)
    got = r["windows"][-1]["active"]
    assert got["wape"] == pytest.approx(np.abs(np.array(p) - y).sum() / np.sum(y), abs=1e-4)
    assert got["bias"] == pytest.approx((np.array(p) - y).sum() / np.sum(y), abs=1e-4)
    assert got["interval_coverage"] == pytest.approx(np.mean(inside), abs=1e-3)


def test_changing_later_demand_never_changes_an_earlier_window(W, ds):
    later = W.copy()
    later.iloc[-28:] = later.iloc[-28:] * 3 + 5
    a, b = report(W, ds, windows=3), report(later, ds, windows=3)
    assert a["windows"][:2] == b["windows"][:2] and a["windows"][2] != b["windows"][2]


def test_missing_demand_is_counted_and_excluded_never_read_as_zero(W, ds):
    holes = W.astype(float).copy()
    holes.iloc[-10:, 0] = np.nan
    full, gap = report(W, ds, windows=2)["windows"][-1], report(holes, ds, windows=2)["windows"][-1]
    assert gap["data"]["missing_series_days"] == 10 and gap["data"]["completeness"] < 1.0 == full["data"]["completeness"]
    assert gap["active"]["n"] == full["active"]["n"] - gap["active"]["excluded"] and gap["active"]["excluded"] >= 1
    zeroed = holes.fillna(0.0)
    assert report(zeroed, ds, windows=2)["windows"][-1]["active"]["wape"] != gap["active"]["wape"]


def test_short_history_gives_no_windows_and_says_so(ds, W):
    r = report(W.iloc[:40], ds, windows=6)
    assert r["windows"] == [] and "not enough history" in r["note"]


def test_the_report_states_what_it_is_not(W, ds):
    r = report(W, ds, windows=2)
    text = " ".join(r["limitations"]).lower()
    assert "report only" in text and "not out-of-sample" in text and "no threshold" in text
    assert r["demand_level"]["series_compared"] > 0 and r["demand_level"]["ratio_quartiles"][0] <= r["demand_level"]["ratio_quartiles"][2]


def test_the_endpoint_needs_authentication_and_changes_nothing(client, tokens):
    assert client.get("/monitoring/forecast").status_code == 401
    before = client.get("/models", headers=tokens["vera"]).json()
    r = client.get("/monitoring/forecast", headers=tokens["vera"])
    assert r.status_code == 200 and r.json()["windows"] and r.json()["model"]["fingerprint"]
    assert client.get("/models", headers=tokens["vera"]).json() == before


def test_a_recorded_target_without_a_forecast_is_counted_apart_from_a_missing_target(W, ds):
    holes = W.astype(float).copy()
    holes.iloc[-60:-10, 0] = np.nan                                                # too little recent data to forecast, targets after it recorded
    active = report(holes, ds, windows=1)["windows"][-1]["active"]
    assert active["unforecastable"] >= 1 and active["n"] + active["excluded"] + active["unforecastable"] == 4 * W.shape[1]


def test_a_series_or_trailing_days_with_no_records_at_all_still_count_as_missing(W, ds):
    series = list(W.columns)
    without_one = W.drop(columns=[series[0]])
    r = monitoring.forecast_report(without_one, classes(ds), services.DEFAULT_ROUTER, windows=1, series=series, as_of=W.index[-1])
    assert r["windows"][-1]["data"]["missing_series_days"] == 28
    r = monitoring.forecast_report(W.iloc[:-10], classes(ds), services.DEFAULT_ROUTER, windows=1, series=series, as_of=W.index[-1])
    last = r["windows"][-1]
    assert last["last_target_day"] == str(W.index[-1].date()) and last["data"]["missing_series_days"] == 10 * len(series)


def test_gaps_before_a_window_are_reported_as_forecast_input_completeness(W, ds):
    holes = W.astype(float).copy()
    holes.iloc[-56:-28] = holes.iloc[-56:-28].mask(holes.iloc[-56:-28].index.day_of_week.to_series(index=holes.index[-56:-28]) >= 5, axis=0)
    data = report(holes, ds, windows=1)["windows"][-1]["data"]
    assert data["completeness"] == 1.0 and data["input_completeness"] == pytest.approx(20 / 28, abs=1e-4)


def test_the_demand_level_compares_like_weekdays_so_unrecorded_weekends_do_not_look_like_a_change(ds):
    days = pd.date_range("2025-01-01", periods=300)
    weekly = pd.DataFrame({("LOC-A", "MED-001"): np.where(days.day_of_week >= 5, 2.0, 12.0)}, index=days)
    gappy = weekly.copy()
    recent = gappy.index[-28:]
    gappy.loc[recent[(recent.day_of_week == 5)][1:], :] = np.nan            # most recent weekends unrecorded, one of each weekend day kept
    gappy.loc[recent[(recent.day_of_week == 6)][1:], :] = np.nan
    assert monitoring._demand_level(gappy)["ratio_quartiles"][1] == pytest.approx(1.0, abs=1e-3)


def test_interval_width_score_and_absolute_error_match_an_independent_computation(W, ds):
    r = report(W, ds, windows=1)
    cls, end = classes(ds), len(W) - 1
    y, p, lo, hi = [], [], [], []
    for key in W.columns:
        route = services.DEFAULT_ROUTER["routes"].get(cls[key[1]], services.DEFAULT_ROUTER["fallback"])
        F = forecast_with(route["method"], W[[key]], 7)
        for t in (end - 7 * k for k in range(1, 5)):
            f = max(float(F.iloc[t, 0]), 0.0)
            sd = np.sqrt(max(f, 0.5))
            y.append(float(W[key].iloc[t + 1:t + 8].mean())); p.append(f); lo.append(max(f + route["z_lo"] * sd, 0.0)); hi.append(f + route["z_hi"] * sd)
    y, p, lo, hi = map(np.array, (y, p, lo, hi))
    score = (hi - lo) + 10 * np.maximum(lo - y, 0) + 10 * np.maximum(y - hi, 0)          # 2 / alpha with alpha = 0.2 for a nominal 80% interval
    got = r["windows"][-1]["active"]
    assert got["mae"] == pytest.approx(np.abs(p - y).mean(), abs=1e-4)
    assert got["interval_width"] == pytest.approx((hi - lo).mean(), abs=1e-3) and got["interval_score"] == pytest.approx(score.mean(), abs=1e-3)
    assert all({"interval_coverage", "interval_width", "interval_score"} <= set(v["active"]) for v in r["by_class"].values())


def test_scaled_error_compares_with_repeating_the_last_week_and_is_undefined_where_that_never_erred(W, ds):
    flat = W.astype(float).copy()
    flat.iloc[:, 0] = 4.0                                                     # constant demand: the last-week forecast has no error to scale by
    flat.iloc[-28:, 0] = 6.0
    r = report(flat, ds, windows=1)
    active = r["windows"][-1]["active"]
    assert active["scaled_series"] == W.shape[1] - 1 and active["scaled_undefined"] == 1 and active["median_scaled_error"] > 0
    assert r["series"]["scale_undefined"] == 1 and list(W.columns[0]) not in [[s["location_id"], s["med_id"]] for s in r["series"]["largest_scaled_error"]]


def test_the_scale_uses_only_demand_before_the_oldest_window(W, ds):
    later = W.astype(float).copy()
    later.iloc[-56:] = later.iloc[-56:] * 4                                   # inside the two windows: must not shrink or grow the scale
    a, b = report(W, ds, windows=2), report(later, ds, windows=2)
    assert a["series"]["scales_fingerprint"] == b["series"]["scales_fingerprint"]


def test_per_series_errors_are_listed_largest_first_with_their_sample_size(W, ds):
    s = report(W, ds, windows=3)["series"]
    values = [x["scaled_mae"] for x in s["largest_scaled_error"]]
    assert len(values) == 5 and values == sorted(values, reverse=True) and all(x["n"] == 12 for x in s["largest_scaled_error"])
    q = s["scaled_mae_quartiles"]
    assert q[0] <= q[1] <= q[2] <= values[0]


def test_nothing_in_the_report_is_not_a_number(W, ds):
    import json
    holes = W.astype(float).copy()
    holes.iloc[:, 0] = np.nan
    holes.iloc[:, 1] = 0.0
    json.dumps(report(holes, ds, windows=2), allow_nan=False)


def test_one_series_with_a_tiny_scale_does_not_set_the_windows_scaled_error(W, ds):
    spiky = W.astype(float).copy()
    spiky.iloc[:, 0] = 0.0
    spiky.iloc[100, 0] = 1.0                        # almost no error to scale by ...
    spiky.iloc[-20:, 0] = 5.0                       # ... then demand that the trailing forecast lags
    active = report(spiky, ds, windows=1)["windows"][-1]["active"]
    assert active["median_scaled_error"] < 3 and report(spiky, ds, windows=1)["series"]["largest_scaled_error"][0]["med_id"] == W.columns[0][1]


def test_each_window_shows_every_group_and_which_group_lost_its_data(W, ds):
    kinds = classes(ds)
    group = sorted(set(kinds.values()))[0]
    holes = W.copy()
    holes.iloc[-10:, [i for i, key in enumerate(W.columns) if kinds[key[1]] == group]] = float("nan")
    r = report(holes, ds, windows=2)
    for w in r["windows"]:
        assert set(w["by_class"]) == set(kinds.values())
        assert sum(g["n"] for g in w["by_class"].values()) == w["active"]["n"]
        assert sum(g["excluded"] for g in w["by_class"].values()) == w["active"]["excluded"]
    last = r["windows"][-1]["by_class"]
    assert last[group]["excluded"] > 0 and all(v["excluded"] == 0 for k, v in last.items() if k != group)
    assert r["by_class"][group]["active"]["excluded"] > 0


def test_series_are_classified_by_demand_pattern_without_reading_the_scored_windows():
    days = pd.date_range("2026-01-01", periods=200)
    smooth = np.full(200, 10.0)
    erratic = np.where(np.arange(200) % 2 == 0, 1.0, 30.0)
    intermittent = np.where(np.arange(200) % 3 == 0, 5.0, 0.0)
    lumpy = np.where(np.arange(200) % 3 == 0, np.where(np.arange(200) % 2 == 0, 1.0, 30.0), 0.0)
    silent = np.where(np.arange(200) < 100, 0.0, 4.0)                 # no demand before the cut: unclassified, not "smooth" at zero
    frame = pd.DataFrame(np.column_stack([smooth, erratic, intermittent, lumpy, silent]), index=days)
    assert list(monitoring._demand_patterns(frame, before=100)) == ["smooth", "erratic", "intermittent", "lumpy", "not classified"]
    changed = frame.copy()
    changed.iloc[100:, 0] = 0.0
    assert list(monitoring._demand_patterns(changed, before=100)) == list(monitoring._demand_patterns(frame, before=100))


def test_the_pattern_groups_cover_every_scored_forecast_once(W, ds):
    r = report(W, ds, windows=3)
    assert sum(g["active"]["n"] for g in r["by_pattern"].values()) == sum(w["active"]["n"] for w in r["windows"])
    assert sum(g["series"] for g in r["by_pattern"].values()) == W.shape[1]
    assert set(r["by_pattern"]) <= {"smooth", "erratic", "intermittent", "lumpy", "not classified"}


def test_the_report_classifies_from_days_before_the_oldest_window_only(W, ds):
    later = W.astype(float).copy()
    cut = len(later) - 28 * 10                                                    # ten windows: far more scored days than earlier ones
    later.iloc[cut:] = 0.0
    later.iloc[cut::10] = 500.0                                                   # would turn every series lumpy if it were read
    a, b = report(W, ds, windows=10), report(later, ds, windows=10)
    assert {k: v["series"] for k, v in a["by_pattern"].items()} == {k: v["series"] for k, v in b["by_pattern"].items()}


def test_unrecorded_days_are_not_counted_as_days_between_demands():
    daily_but_half_recorded = np.where(np.arange(200) % 2 == 0, 10.0, np.nan)
    frame = pd.DataFrame(daily_but_half_recorded, index=pd.date_range("2026-01-01", periods=200))
    assert list(monitoring._demand_patterns(frame, before=200)) == ["smooth"]


def test_each_pattern_group_matches_an_independent_computation_and_counts_what_it_left_out(W, ds):
    holes = W.astype(float).copy()
    holes.iloc[-60:-10, 0] = np.nan                                                # targets recorded but not forecastable
    holes.iloc[-5:, 1] = np.nan                                                    # targets not recorded
    r = report(holes, ds, windows=1)
    patterns = monitoring._demand_patterns(holes, len(holes) - 28)
    cls, end = classes(ds), len(holes) - 1
    for name, group in r["by_pattern"].items():
        y, p, ref, inside, excluded, unforecastable = [], [], [], [], 0, 0
        for key in (k for k, pattern in zip(holes.columns, patterns, strict=True) if pattern == name):
            route = services.DEFAULT_ROUTER["routes"].get(cls[key[1]], services.DEFAULT_ROUTER["fallback"])
            F, M = forecast_with(route["method"], holes[[key]], 7), forecast_with("ma28", holes[[key]], 7)
            for t in (end - 7 * k for k in range(1, 5)):
                future = holes[key].iloc[t + 1:t + 8]
                f, m = float(F.iloc[t, 0]), float(M.iloc[t, 0])
                if future.isna().any():
                    excluded += 1
                elif not (np.isfinite(f) and np.isfinite(m)):
                    unforecastable += 1
                else:
                    f, sd = max(f, 0.0), np.sqrt(max(f, 0.5))
                    y.append(float(future.mean()))
                    p.append(f)
                    ref.append(max(m, 0.0))
                    inside.append(max(f + route["z_lo"] * sd, 0.0) <= y[-1] <= f + route["z_hi"] * sd)
        y, p, ref = np.array(y), np.array(p), np.array(ref)
        got = group["active"]
        assert (got["n"], got["excluded"], got["unforecastable"]) == (len(y), excluded, unforecastable)
        assert got["wape"] == pytest.approx(np.abs(p - y).sum() / y.sum(), abs=1e-4)
        assert got["bias"] == pytest.approx((p - y).sum() / y.sum(), abs=1e-4)
        assert got["interval_coverage"] == pytest.approx(np.mean(inside), abs=1e-3)
        assert group["reference"]["wape"] == pytest.approx(np.abs(ref - y).sum() / y.sum(), abs=1e-4)
        assert group["medications"] == len({k[1] for k, pattern in zip(holes.columns, patterns, strict=True) if pattern == name})
    total = r["windows"][-1]["active"]
    for key in ("excluded", "unforecastable"):
        assert sum(g["active"][key] for g in r["by_pattern"].values()) == total[key] > 0
