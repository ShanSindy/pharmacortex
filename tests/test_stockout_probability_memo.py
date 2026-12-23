"""The stockout-probability optimisation changes how fast the answer is produced, never the answer: the per-snapshot memo and the vectorised reorder-policy inference
are compared with the original calculation on identical synthetic inputs (exact equality), and the memo's keys, bounds, copies and concurrency are checked."""
import threading

import pandas as pd
import pytest

from pharmacortex import reco_explain, reco_readiness
from pharmacortex import recommend as reco
from pharmacortex import risk_prob as rp
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate


@pytest.fixture(scope="module")
def worlds():
    out = []
    for seed, n, slow in ((5, 6, 2), (9201, 10, 4), (31, 4, 1)):
        ds = generate(seed=seed, n_meds=n, days=420, slow_movers=slow)
        out.append((ds, Snapshot(ds, ds.inventory.date.max())))
    return out


def pairs(ds):
    return [(loc, med) for loc in ds.locations.location_id for med in ds.catalog.med_id]


def frames(snap, loc, med):
    po = snap._po[(snap._po.location_id == loc) & (snap._po.med_id == med)].sort_values("order_date")
    inv = snap._inv_hist[(snap._inv_hist.location_id == loc) & (snap._inv_hist.med_id == med)].set_index("date").on_hand
    return po, inv


def test_vectorised_positions_equal_the_original_scan_for_every_series(worlds):
    n = 0
    for ds, snap in worlds:
        for loc, med in pairs(ds):
            po, inv = frames(snap, loc, med)
            fast = rp._vectorised_positions(po, inv)
            assert fast is not None and fast == rp._legacy_positions(po, inv), (loc, med)
            n += 1
    assert n > 60


def test_data_the_vectorised_version_does_not_cover_uses_the_original_scan(worlds):
    ds, snap = worlds[0]
    loc, med = pairs(ds)[0]
    po, inv = frames(snap, loc, med)
    assert rp._vectorised_positions(po.assign(qty_ordered=po.qty_ordered.astype(float) + 0.5), inv) is None        # non-integer quantities
    nullable = po.assign(qty_received=po.qty_received.astype("Int64"))
    nullable.loc[nullable.index[0], "qty_received"] = pd.NA
    assert rp._vectorised_positions(nullable, inv) is None                                                         # nullable integers with a missing value
    dup = pd.concat([inv, inv.iloc[:1]])
    assert rp._vectorised_positions(po, dup) is None                                                               # repeated inventory date
    assert rp._vectorised_positions(po, inv.astype(float).where(inv.index != inv.index[3])) is None               # missing inventory value


def test_memoised_probability_equals_the_unmemoised_one_for_every_series(worlds):
    for ds, snap in worlds:
        for loc, med in pairs(ds):
            assert rp.stockout_probability(snap, loc, med) == rp._compute_stockout_probability(snap, loc, med)
            assert rp.stockout_probability(snap, loc, med) == rp._compute_stockout_probability(snap, loc, med)      # a hit is identical too


def test_recommendations_explanations_and_readiness_are_identical_before_and_after(worlds, monkeypatch):
    """'Before' = memo bypassed and the original scan; 'after' = shipped behaviour. Whole dictionaries, so quantities, probabilities, forecast inputs, explanations,
    uncertainty, missing-data notes, trigger labels, zero-demand and no-recommendation cases are all compared."""
    configs = [{}, {"trigger": "review_aware"}, {"service_z": 0.0}, {"trigger": "review_aware", "service_z": 2.05}, {"forecast_daily": 0.0}]
    for ds, _ in worlds:
        for loc, med in pairs(ds)[::3]:
            for cfg in configs:
                fresh_after = Snapshot(ds, ds.inventory.date.max())
                after = (reco.recommend(fresh_after, loc, med, **cfg), reco_explain.explain(fresh_after, loc, med, cfg.get("trigger", "lead_only")), reco_readiness.snapshot(fresh_after, loc, med))
                with monkeypatch.context() as m:
                    m.setattr(rp, "CACHE_ENABLED", False)
                    m.setattr(rp, "_vectorised_positions", lambda po, inv: None)
                    fresh_before = Snapshot(ds, ds.inventory.date.max())
                    before = (reco.recommend(fresh_before, loc, med, **cfg), reco_explain.explain(fresh_before, loc, med, cfg.get("trigger", "lead_only")), reco_readiness.snapshot(fresh_before, loc, med))
                a, b = list(after), list(before)
                a[2].pop("assessed_at", None); b[2].pop("assessed_at", None)          # wall-clock stamp of the assessment, not an input
                assert a == b, (loc, med, cfg)


def test_cache_keys_distinguish_every_argument_and_every_snapshot(worlds):
    ds, snap = worlds[0]
    loc, med = pairs(ds)[0]
    s = Snapshot(ds, snap.as_of)
    base = rp.stockout_probability(s, loc, med)
    assert rp.cache_info(s) == {"hits": 0, "misses": 1, "evictions": 0, "entries": 1}
    variants = [dict(horizon=3), dict(n_sims=50), dict(reorder=False), dict(robust=False)]
    for v in variants:
        assert rp.stockout_probability(s, loc, med, **v) == rp._compute_stockout_probability(s, loc, med, **v)
    assert rp.cache_info(s)["entries"] == 1 + len(variants) and rp.cache_info(s)["misses"] == 1 + len(variants)
    rp.stockout_probability(s, loc, med)
    assert rp.cache_info(s)["hits"] == 1
    other = Snapshot(ds, snap.as_of - pd.Timedelta(days=7))                           # a different as_of is a different snapshot with its own empty memo
    assert rp.cache_info(other)["entries"] == 0
    assert rp.stockout_probability(other, loc, med) == rp._compute_stockout_probability(other, loc, med) and rp.cache_info(s)["entries"] == 1 + len(variants)
    assert base == rp.stockout_probability(s, loc, med)


def test_a_replaced_input_is_never_answered_from_a_stale_entry(worlds):
    ds, snap = worlds[0]
    loc, med = next(k for k in pairs(ds) if snap.forecast_daily(*k) > 0)
    s = Snapshot(ds, snap.as_of)
    rp.stockout_probability(s, loc, med)
    s._inv = s._inv.assign(on_hand=0)
    assert rp.stockout_probability(s, loc, med) == rp._compute_stockout_probability(s, loc, med)
    assert rp.stockout_probability(s, loc, med)["on_hand"] == 0
    s._po = s._po.iloc[0:0]
    assert rp.stockout_probability(s, loc, med) == rp._compute_stockout_probability(s, loc, med)
    assert rp.stockout_probability(s, loc, med)["pending_orders"] == 0


def test_callers_get_copies_so_a_stored_result_cannot_be_altered(worlds):
    ds, snap = worlds[0]
    loc, med = next(k for k in pairs(ds) if snap.forecast_daily(*k) > 0)
    s = Snapshot(ds, snap.as_of)
    first = rp.stockout_probability(s, loc, med)
    expect = rp._compute_stockout_probability(s, loc, med)
    first["p_stockout"] = 0.999; first.get("policy") and first["policy"].append(1.0)
    second = rp.stockout_probability(s, loc, med)
    second["on_hand"] = -1
    assert rp.stockout_probability(s, loc, med) == expect


def test_the_memo_is_bounded_and_evicts_the_least_recently_used(worlds, monkeypatch):
    ds, snap = worlds[0]
    s = Snapshot(ds, snap.as_of)
    monkeypatch.setattr(rp, "CACHE_MAX_ENTRIES", 3)
    ks = pairs(ds)[:6]
    for k in ks:
        rp.stockout_probability(s, *k)
    info = rp.cache_info(s)
    assert info["entries"] == 3 and info["evictions"] == len(ks) - 3 and info["misses"] == len(ks)
    rp.stockout_probability(s, *ks[-1])
    assert rp.cache_info(s)["hits"] == 1                         # the newest survived
    rp.stockout_probability(s, *ks[0])
    assert rp.cache_info(s)["misses"] == len(ks) + 1             # the oldest was evicted and is recomputed, with the same value
    assert rp.stockout_probability(s, *ks[0]) == rp._compute_stockout_probability(s, *ks[0])


def test_failed_and_invalid_calculations_are_not_stored(worlds):
    ds, snap = worlds[0]
    s = Snapshot(ds, snap.as_of)
    for _ in range(2):
        with pytest.raises(KeyError):
            rp.stockout_probability(s, "LOC-ZZ", "MED-999")
    assert rp.cache_info(s)["entries"] == 0 and rp.cache_info(s)["misses"] == 2


def test_concurrent_callers_get_identical_results_and_the_memo_stays_consistent(worlds):
    ds, snap = worlds[1]
    s = Snapshot(ds, snap.as_of)
    keys = pairs(ds)
    expect = {k: rp._compute_stockout_probability(s, *k) for k in keys}
    got: list = []
    errors: list = []

    def work():
        try:
            got.append({k: rp.stockout_probability(s, *k) for k in keys})
        except Exception as e:    # noqa: BLE001
            errors.append(e)
    ths = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in ths]; [t.join() for t in ths]
    assert not errors and len(got) == 6 and all(g == expect for g in got)
    info = rp.cache_info(s)
    assert info["entries"] == len(keys) and info["hits"] + info["misses"] == 6 * len(keys)
    assert info["misses"] == len(keys)                  # single flight: each distinct calculation ran exactly once however many threads asked


def test_disabling_the_memo_bypasses_it(worlds, monkeypatch):
    ds, snap = worlds[0]
    s = Snapshot(ds, snap.as_of)
    monkeypatch.setattr(rp, "CACHE_ENABLED", False)
    rp.stockout_probability(s, *pairs(ds)[0])
    assert rp.cache_info(s)["entries"] == 0


def test_a_failing_leader_does_not_poison_waiting_callers(worlds, monkeypatch):
    ds, snap = worlds[0]
    s = Snapshot(ds, snap.as_of)
    k = pairs(ds)[0]
    real = rp._compute_stockout_probability
    state = {"n": 0}
    gate = threading.Event()

    def flaky(*a, **kw):
        state["n"] += 1
        if state["n"] == 1:
            gate.wait(2)
            raise RuntimeError("boom")
        return real(*a, **kw)
    monkeypatch.setattr(rp, "_compute_stockout_probability", flaky)
    results, errs = [], []

    def call():
        try:
            results.append(rp.stockout_probability(s, *k))
        except RuntimeError as e:
            errs.append(e)
    t1 = threading.Thread(target=call); t1.start()
    while state["n"] < 1:
        pass
    t2 = threading.Thread(target=call); t2.start()
    gate.set(); t1.join(); t2.join()
    assert len(errs) == 1 and len(results) == 1 and results[0] == real(s, *k)           # the leader failed, the waiter computed its own result
    assert rp.cache_info(s)["entries"] == 1


def test_a_very_long_order_history_uses_the_original_scan(worlds, monkeypatch):
    ds, snap = worlds[0]
    loc, med = pairs(ds)[0]
    po, inv = frames(snap, loc, med)
    assert rp._vectorised_positions(po, inv) is not None
    monkeypatch.setattr(rp, "MAX_VECTORISED_ORDERS", len(po) - 1)
    assert rp._vectorised_positions(po, inv) is None


def _fingerprint(snap):
    """Deep copies of every frame the snapshot owns, plus the identity of the mapping and of each series in it."""
    frames_ = {k: getattr(snap, k).copy(deep=True) for k in ("_demand", "_inv_hist", "_inv", "_lots", "_po", "_catalog")}
    series = {k: (id(v), v.copy(deep=True)) for k, v in snap._series.items()}
    return frames_, id(snap._series), series, {k: id(getattr(snap, k)) for k in frames_}


def test_supported_read_paths_never_modify_a_snapshot(worlds):
    """The memo's one assumption, checked: every read path the application uses (risk screens, the ten assistant tools, recommendation, explanation, readiness,
    the probability itself, with and without the memo) leaves the snapshot's frames and series exactly as built."""
    from pharmacortex.tools import ToolBox
    ds, snap0 = worlds[0]
    snap = Snapshot(ds, snap0.as_of)                                               # fresh: not shared with the other tests
    before = _fingerprint(snap)
    tb = ToolBox(snap)
    ok: dict[str, int] = {}
    loc, med = pairs(ds)[0]
    sup = str(snap._catalog.loc[med, "supplier_id"])
    for loc, med in pairs(ds)[:12]:
        snap.stockout_risk(loc, med); snap.expiry_risk(loc, med); snap.anomalies(loc, med); snap.forecast_daily(loc, med)
        for flag in (True, False):
            rp.CACHE_ENABLED = flag
            try:
                rp.stockout_probability(snap, loc, med)
                rp.stockout_probability(snap, loc, med, reorder=False, robust=False)
            finally:
                rp.CACHE_ENABLED = True
        for trig in ("lead_only", "review_aware"):
            try:
                reco.recommend(snap, loc, med, trigger=trig)
                reco_explain.explain(snap, loc, med, trig)
            except (KeyError, ValueError):
                pass
        reco_readiness.snapshot(snap, loc, med)
        for name, args in (("get_stockout_risk", {}), ("get_expiry_risk", {}), ("get_anomalies", {}), ("get_stockout_probability", {}), ("get_recommendation_readiness", {}),
                           ("get_replenishment_advice", {})):
            try:
                tb.call(name, {"location_id": loc, "med_id": med, **args}); ok[name] = ok.get(name, 0) + 1
            except Exception:                                                      # noqa: BLE001  (a ToolError for an unsupported series is fine; mutation is what is checked)
                pass
    snap.location_flags(loc); snap.lead_stats(sup)
    for name, args in (("get_location_risk_flags", {"location_id": loc}), ("rank_stockout_probability", {"location_id": loc}), ("get_supplier_lead_time", {"med_id": med}),
                       ("get_supplier_profile", {"supplier_id": sup})):
        tb.call(name, args)
    assert len(ok) == 6 and min(ok.values()) > 0, ok                             # every per-series tool really ran
    after = _fingerprint(snap)
    for k in before[0]:
        pd.testing.assert_frame_equal(before[0][k], after[0][k])
    assert before[1] == after[1] and before[3] == after[3]                         # same mapping object, same frame objects
    assert before[2].keys() == after[2].keys()
    for k, (i, s) in before[2].items():
        assert after[2][k][0] == i
        pd.testing.assert_series_equal(s, after[2][k][1])


def test_replacing_the_series_a_call_uses_is_detected_and_a_used_snapshot_can_be_copied(worlds):
    import copy
    import pickle
    ds, _ = worlds[2]
    snap = Snapshot(ds, ds.inventory.date.max())
    loc, med = pairs(ds)[0]
    rp.stockout_probability(snap, loc, med)
    snap._series[(loc, med)] = snap._series[(loc, med)] * 0                        # what-if code replacing one series object
    rp.stockout_probability(snap, loc, med)
    assert rp.cache_info(snap)["misses"] == 2                                      # recomputed, not served from the old entry
    assert copy.deepcopy(snap).__dict__["_riskprob_memo"].entries == {}            # a copy gets a fresh, empty memo
    assert pickle.loads(pickle.dumps(snap.__dict__["_riskprob_memo"])).entries == {}
