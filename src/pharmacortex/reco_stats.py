"""Paired, cluster-aware comparison of two replenishment policies from per-case replay results (evaluation only).

Every case is replayed under every policy from the same starting state against the same demand and supply realization, so policies are compared
*within* a case (paired). Cases are not independent samples: the two start days of one location-medication pair, and all pairs of one seed, share
demand and supply history. The bootstrap therefore resamples whole clusters (default: a seed + location + medication pair), never single cases or days.

What it reports for a metric: the estimate of (policy a) - (policy b) on all cases, a percentile interval from `n_boot` cluster resamples, and a verdict
that is only "a_better", "b_better" or "inconclusive" (the interval excludes zero in a direction, or it does not), or "insufficient_evidence" with fewer
than `MIN_CLUSTERS` clusters. There is no performance threshold in here: whether a difference *matters* operationally is a decision for the owner of the
policy, and a statistically clear difference on synthetic data is not evidence about a real pharmacy. Deterministic given `seed`."""
from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np

MIN_CLUSTERS = 20
# operating-cost quantities with no inherent good direction (more stock buys service; fewer orders is not "better" in itself): verdicts say lower/higher
TRADEOFF_METRICS = frozenset({"mean_on_hand", "mean_on_hand_value", "n_orders", "units_ordered", "units_received", "turnover"})

# cluster keys: how cases are grouped into dependent units
CLUSTERS: dict[str, Callable[[dict], tuple]] = {
    "pair": lambda r: (r["seed"], r["loc"], r["med"]),          # primary: the same pair at different start days shares its demand process
    "medication": lambda r: (r["seed"], r["med"]),               # sensitivity: also shares supplier, catalog attributes and disruption windows
    "supplier": lambda r: (r["seed"], r["supplier"]),            # sensitivity: pairs of one supplier share its disruption windows (needs the "supplier" key in the rows)
    "seed": lambda r: (r["seed"],),                              # most conservative: only a handful of clusters (usually "insufficient_evidence")
}


def _totals(rows: Sequence[dict], cluster: str, columns: Callable[[dict], Sequence[float]]) -> np.ndarray:
    keys: dict[tuple, list[Sequence[float]]] = {}
    for r in rows:
        keys.setdefault(CLUSTERS[cluster](r), []).append(columns(r))
    return np.array([np.sum(v, axis=0) for v in keys.values()], dtype=float)       # clusters x columns


def compare(rows: Sequence[dict], a: str, b: str, metric: str = "fill_rate", cluster: str = "pair", n_boot: int = 4000, seed: int = 20260101,
            level: float = 0.95, higher_is_better: bool | None = None) -> dict:
    """Paired comparison of policy `a` against `b` on `metric`.

    Metrics: `fill_rate` (pooled ratio, 1 - total unmet / total demand), `cases_with_stockout` (share of cases with a stockout day), and any per-case
    scalar in the rows (e.g. `stockout_days`, `n_orders`, `expired_units`), compared as the mean over cases. For `fill_rate` higher is better; for the
    other outcome metrics lower is better unless `higher_is_better` is given. For the trade-off metrics (`TRADEOFF_METRICS`) the verdict is "a_lower" /
    "a_higher" and makes no judgement of which is better."""
    if metric == "fill_rate":
        cols = lambda r: (r["policies"][a]["unmet"], r["policies"][b]["unmet"], r["policies"][a]["demand"], 1.0)   # noqa: E731
        stat = lambda t: (t[:, 1].sum() - t[:, 0].sum()) / t[:, 2].sum() if t[:, 2].sum() > 0 else 0.0   # noqa: E731  (fill_a - fill_b)
        better_high = True
    elif metric == "cases_with_stockout":
        cols = lambda r: (float(r["policies"][a]["stockout_days"] > 0), float(r["policies"][b]["stockout_days"] > 0), 0.0, 1.0)   # noqa: E731
        stat = lambda t: (t[:, 0].sum() - t[:, 1].sum()) / t[:, 3].sum()   # noqa: E731
        better_high = False
    else:
        cols = lambda r: (r["policies"][a][metric], r["policies"][b][metric], 0.0, 1.0)   # noqa: E731
        stat = lambda t: (t[:, 0].sum() - t[:, 1].sum()) / t[:, 3].sum()   # noqa: E731
        better_high = bool(higher_is_better)
    t = _totals(rows, cluster, cols)
    k = len(t)
    est = float(stat(t)) if k else 0.0
    out = {"a": a, "b": b, "metric": metric, "cluster": cluster, "n_cases": len(rows), "n_clusters": k, "estimate_a_minus_b": est, "level": level,
           "n_boot": n_boot, "ci": None, "verdict": "insufficient_evidence"}
    if k < MIN_CLUSTERS:
        return out
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, k, size=(n_boot, k))
    boots = np.empty(n_boot)
    for i in range(n_boot):
        boots[i] = stat(t[idx[i]])
    lo, hi = np.quantile(boots, [(1 - level) / 2, 1 - (1 - level) / 2])
    out["ci"] = [float(lo), float(hi)]
    if lo > 0 or hi < 0:
        a_higher = lo > 0                  # the interval lies entirely above (a higher than b) or below zero
        if metric in TRADEOFF_METRICS:
            out["verdict"] = "a_higher" if a_higher else "a_lower"
        else:
            out["verdict"] = "a_better" if a_higher == better_high else "b_better"
    else:
        out["verdict"] = "inconclusive"
    return out


def non_dominated(points: dict[str, dict[str, float]], higher_is_better: dict[str, bool]) -> list[str]:
    """Names of the configurations that no other configuration beats: B dominates A when B is at least as good on every listed metric and strictly better
    on at least one. Point estimates only (no uncertainty): use it to see the shape of a trade-off, not to claim that one configuration is better."""
    def beats(b: dict[str, float], a: dict[str, float]) -> bool:
        better_or_equal = all((b[m] >= a[m]) if hi else (b[m] <= a[m]) for m, hi in higher_is_better.items())
        strictly = any((b[m] > a[m]) if hi else (b[m] < a[m]) for m, hi in higher_is_better.items())
        return better_or_equal and strictly
    return [a for a, pa in points.items() if not any(beats(pb, pa) for b, pb in points.items() if b != a)]
