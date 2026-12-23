"""Before/after measurement and equivalence check for the stockout-probability optimisation (per-snapshot memo + vectorised `infer_reorder_policy`).

    python experiments/probability_optimization_benchmark.py [--out docs/results/probability_optimization_benchmark.json] [--reps 5]

"Before" = the previous behaviour on the same code base: the memo bypassed (`risk_prob.CACHE_ENABLED = False`) and the original per-order pandas scan
(`_vectorised_positions` returning None, so `_legacy_positions` runs). "After" = the shipped behaviour. Same machine, same synthetic datasets, same call
(`recommend.recommend` for every series, which is what recommendation generation calls per series). Every workload first proves equivalence: the full recommendation
dictionaries of before and after are equal for every series. Nothing here uses the database; the SQL cost of generation is measured separately in
`experiments/performance_measure.py`. Memory is process RSS (psutil, if installed) and `tracemalloc` for the memo. Synthetic data only."""
import argparse
import json
import platform
import statistics
import sys
import threading
import time
import tracemalloc
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
warnings.filterwarnings("ignore")
from pharmacortex import recommend as reco  # noqa: E402
from pharmacortex import risk_prob as rp  # noqa: E402
from pharmacortex.risk import Snapshot  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

try:
    import psutil
except ImportError:      # optional
    psutil = None

WORKLOADS = {"48 series": (12, 4, 7), "108 series (reported baseline)": (30, 6, 2026), "216 series (bounded larger)": (60, 12, 11)}


def series(ds):
    return [(loc, med) for loc in ds.locations.location_id for med in ds.catalog.med_id]


def generate_all(snap, pairs):
    return {k: reco.recommend(snap, *k) for k in pairs}


class Mode:
    def __init__(self, before: bool):
        self.before = before

    def __enter__(self):
        self.saved = (rp.CACHE_ENABLED, rp._vectorised_positions)
        if self.before:
            rp.CACHE_ENABLED = False
            rp._vectorised_positions = lambda po, inv: None
        else:
            rp.CACHE_ENABLED = True

    def __exit__(self, *a):
        rp.CACHE_ENABLED, rp._vectorised_positions = self.saved


def timed(fn):
    t, c = time.perf_counter(), time.process_time()
    out = fn()
    return out, time.perf_counter() - t, time.process_time() - c


def spread(xs):
    return {"n": len(xs), "median_s": round(statistics.median(xs), 3), "min_s": round(min(xs), 3), "max_s": round(max(xs), 3)}


def run_workload(label: str, n_meds: int, slow: int, seed: int, reps: int, proc) -> dict:
    ds = generate(seed=seed, n_meds=n_meds, days=730, slow_movers=slow)
    pairs = series(ds)
    as_of = ds.inventory.date.max()
    row: dict = {"workload": label, "series": len(pairs), "seed": seed}
    with Mode(before=True):
        ref, t_ref, c_ref = timed(lambda: generate_all(Snapshot(ds, as_of), pairs))
        before = [timed(lambda: generate_all(Snapshot(ds, as_of), pairs))[1] for _ in range(max(2, reps // 2))]
        row["before_per_generation"] = spread(before + [t_ref]); row["before_cpu_s_first"] = round(c_ref, 2)
    with Mode(before=False):
        snap = Snapshot(ds, as_of)
        rss0 = proc.memory_info().rss if proc else 0
        new, t_cold, c_cold = timed(lambda: generate_all(snap, pairs))                  # timed without tracemalloc, which would slow it
        probe = Snapshot(ds, as_of)
        tracemalloc.start()
        generate_all(probe, pairs)                                                        # a separate cold generation, traced, only for memory
        cur, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
        memo_bytes = sum(len(json.dumps(v[1], default=str)) for v in probe.__dict__["_riskprob_memo"].entries.values())
        row["equivalent_to_before"] = bool(new == ref) and len(new) == len(ref)
        row["cache_after_cold_generation"] = rp.cache_info(snap) | {"generation_tracemalloc_peak_kib": round(peak / 1024), "memo_payload_json_kib": round(memo_bytes / 1024, 1), "rss_growth_mib": round(((proc.memory_info().rss - rss0) / 2**20), 1) if proc else None}
        cold = [t_cold] + [timed(lambda: generate_all(Snapshot(ds, as_of), pairs))[1] for _ in range(reps - 1)]       # a fresh snapshot each time = empty memo
        warm = [timed(lambda: generate_all(snap, pairs))[1] for _ in range(reps)]                                        # same snapshot: repeated generation
        row["after_cold_memo"] = spread(cold); row["after_warm_memo"] = spread(warm); row["after_cpu_s_cold_first"] = round(c_cold, 2)
        row["cache_after_repeats"] = rp.cache_info(snap)
        shared = Snapshot(ds, as_of); outs: list = []
        ths = [threading.Thread(target=lambda: outs.append(generate_all(shared, pairs))) for _ in range(4)]
        t = time.perf_counter(); [x.start() for x in ths]; [x.join() for x in ths]; wall = time.perf_counter() - t
        row["after_4_concurrent_generations_on_one_snapshot"] = {"wall_s": round(wall, 3), "all_equal_to_before": all(o == ref for o in outs), "cache": rp.cache_info(shared)}
    row["speedup_median_cold_vs_before"] = round(row["before_per_generation"]["median_s"] / row["after_cold_memo"]["median_s"], 1)
    row["speedup_median_warm_vs_before"] = round(row["before_per_generation"]["median_s"] / max(row["after_warm_memo"]["median_s"], 1e-6), 1)

    return row


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="docs/results/probability_optimization_benchmark.json"); ap.add_argument("--reps", type=int, default=5); a = ap.parse_args()
    proc = psutil.Process() if psutil else None
    results = []
    for label, (n_meds, slow, seed) in WORKLOADS.items():
        row = run_workload(label, n_meds, slow, seed, a.reps, proc)
        results.append(row)
        print(f"{label}: before {row['before_per_generation']['median_s']} s, after cold {row['after_cold_memo']['median_s']} s, warm {row['after_warm_memo']['median_s']} s, equivalent={row['equivalent_to_before']}")
    out = {"role": "measurement; synthetic data; same machine and datasets for before and after", "machine": {"platform": platform.platform(), "python": platform.python_version()},
           "reps": a.reps, "workloads": results}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return 0 if all(r["equivalent_to_before"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
