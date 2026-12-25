"""The lot gate reads stock history once per snapshot. It must answer exactly as the scan it replaced, which is kept here as the reference."""
from __future__ import annotations

import copy
import threading

import numpy as np
import pandas as pd
import pytest

from pharmacortex import claims, synth
from pharmacortex.api import services
from pharmacortex.risk import Snapshot


def scan(snap: Snapshot, loc: str, med: str) -> bool:
    """The implementation on main at ab296eb8, verbatim."""
    if snap.missing(loc, med, ("inventory",)):
        return False
    held = sum(lot["qty"] for lot in snap.lots(loc, med))
    inv = snap._inv_hist
    then = inv[(inv.date == snap._lot_date) & (inv.location_id == loc) & (inv.med_id == med)].on_hand
    return held < snap.on_hand(loc, med) or (not then.empty and held < int(then.iloc[0]))


@pytest.fixture(scope="module")
def ds():
    return synth.generate(seed=4242)


def keys(ds) -> list[tuple[str, str]]:
    return [(str(loc), str(med)) for loc in sorted(ds.locations.location_id) for med in sorted(ds.catalog.med_id)] + [("LOC-X", "MED-999")]


def agree(snap: Snapshot, ds) -> set[bool]:
    seen = set()
    for loc, med in keys(ds):
        expected = scan(snap, loc, med)
        assert claims.lots_short_of_stock(snap, loc, med) == expected, (loc, med, snap.as_of)
        seen.add(expected)
    return seen


def changed(ds, **frames):
    return type(ds)(**{**vars(ds), **frames})


def perturbed(ds, rng: np.random.Generator):
    """Missing observations, zero stock, halved lots, lots that are absent and rows in any order."""
    inv = ds.inventory.sample(frac=0.9, random_state=int(rng.integers(1 << 30))).copy()
    inv.loc[inv.sample(frac=0.1, random_state=int(rng.integers(1 << 30))).index, "on_hand"] = 0
    lots = ds.lots.sample(frac=0.7, random_state=int(rng.integers(1 << 30))).copy()
    lots["qty"] = (lots.qty * rng.choice([0, 0.5, 1, 3], size=len(lots))).astype(int)
    return changed(ds, inventory=inv, lots=lots)


@pytest.mark.parametrize("seed", range(6))
def test_perturbed_historical_snapshots_agree(ds, seed):
    rng = np.random.default_rng(seed)
    data = perturbed(ds, rng)
    dates = sorted(data.inventory.date.unique())
    lot_dates = sorted(data.lots.date.unique())
    day = pd.Timedelta(days=1)
    picks = [pd.Timestamp(dates[-1]), pd.Timestamp(lot_dates[-1]), pd.Timestamp(lot_dates[-1]) + day, pd.Timestamp(lot_dates[-1]) - day,      # on, after and before a lot count
             pd.Timestamp(lot_dates[0]), pd.Timestamp(dates[int(rng.integers(len(dates)))])]
    seen: set[bool] = set()
    for as_of in picks:
        seen |= agree(Snapshot(data, as_of), data)
    assert seen == {True, False}                                  # the cases exercise both answers


def test_no_lot_records_at_all_agrees(ds):
    data = changed(ds, lots=ds.lots.iloc[0:0])
    agree(Snapshot(data, data.inventory.date.max()), data)


def test_no_stock_on_the_count_day_agrees(ds):
    lot_date = ds.lots.date.max()
    data = changed(ds, inventory=ds.inventory[ds.inventory.date != lot_date])
    agree(Snapshot(data, data.inventory.date.max()), data)


def test_a_duplicated_count_day_row_is_read_as_the_scan_read_it(ds):
    lot_date = ds.lots.date.max()
    again = ds.inventory[ds.inventory.date == lot_date].assign(on_hand=10_000)
    for frames in ([ds.inventory, again], [again, ds.inventory]):
        data = changed(ds, inventory=pd.concat(frames, ignore_index=True))
        agree(Snapshot(data, data.inventory.date.max()), data)


def test_a_blank_stock_figure_affects_only_its_own_item(ds):
    lot_date = ds.lots.date.max()
    inv = ds.inventory.astype({"on_hand": float})
    blank = inv[(inv.date == lot_date) & (inv.date != inv.date.max())].head(1)
    if blank.empty:                                               # lots counted on the data date: take the data date
        blank = inv[inv.date == lot_date].head(1)
    inv.loc[blank.index, "on_hand"] = np.nan
    data = changed(ds, inventory=inv)
    snap = Snapshot(data, data.inventory.date.max())
    bad = (str(blank.location_id.iloc[0]), str(blank.med_id.iloc[0]))
    for loc, med in keys(data):
        if (loc, med) != bad:
            assert claims.lots_short_of_stock(snap, loc, med) == scan(snap, loc, med)


def test_replacing_a_frame_or_copying_the_snapshot_is_noticed(ds):
    snap = Snapshot(ds, ds.inventory.date.max())
    agree(snap, ds)                                               # fills the memo
    higher = snap._inv_hist.assign(on_hand=snap._inv_hist.on_hand + 10_000)
    for other in (copy.copy(snap), copy.deepcopy(snap), snap):
        other._inv_hist = higher                                  # history only: today's figure would otherwise hide a stale count-day figure
        assert agree(other, ds) >= {True}
    snap._lot_date = sorted(ds.lots.date.unique())[0]
    agree(snap, ds)


def test_a_new_lot_date_alone_is_noticed(ds):
    snap = Snapshot(ds, ds.inventory.date.max())
    agree(snap, ds)
    for lot_date in sorted(ds.lots.date.unique())[:40]:           # only the date changes: the history and the lots stay as they are
        snap._lot_date = pd.Timestamp(lot_date)
        agree(snap, ds)


def test_the_card_does_not_count_unknown_stock_as_covered(ds, monkeypatch):
    last = ds.inventory.date.max()
    data = changed(ds, inventory=ds.inventory[~((ds.inventory.date == last) & (ds.inventory.location_id == "LOC-A"))])
    row = services._record_attention(Snapshot(data, last))["locations"][0]
    assert row["location_id"] == "LOC-A" and row["lots_checked"] == 0 and row["stock_without_lot_record"] == 0


def test_the_card_keeps_what_the_lookups_say_about_short_records(ds):
    last = ds.inventory.date.max()
    recent = last - pd.Timedelta(days=5)
    data = changed(ds, demand=ds.demand[ds.demand.date > recent], purchase_orders=ds.purchase_orders[ds.purchase_orders.order_date > recent])
    notes = " ".join(services._record_attention(Snapshot(data, last))["notes"])
    assert "Demand records begin" in notes and "Purchase order records begin" in notes and "does not prove nothing was wasted" in notes


def test_concurrent_first_reads_agree(ds):
    snap = Snapshot(ds, ds.inventory.date.max())
    expected = [scan(snap, loc, med) for loc, med in keys(ds)]
    results: list = []
    threads = [threading.Thread(target=lambda: results.append([claims.lots_short_of_stock(snap, loc, med) for loc, med in keys(ds)])) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [expected] * 8


def test_the_overview_record_figures_follow_replaced_frames(ds, monkeypatch):
    snap = Snapshot(ds, ds.inventory.date.max())

    class State:
        pass

    State.snap = snap
    monkeypatch.setattr(services, "STATE", State)
    monkeypatch.setattr(services, "_records", ((), {}))
    first = services.record_attention()
    assert services.record_attention() is not None and services.record_attention() == first
    snap._lots = snap._lots.iloc[0:0]
    assert services.record_attention() == services._record_attention(snap) != first
    State.snap = Snapshot(changed(ds, waste=ds.waste.iloc[0:0]), snap.as_of)         # a refresh publishes a new snapshot
    assert all(row["waste_units"] == 0 for row in services.record_attention()["locations"])
