"""Recommendation evaluation gate: hard invariants plus owner-configured performance criteria, evaluated from per-case replay results.

Evaluation only. The gate NEVER promotes, activates or changes a policy: its result always says so, and adopting a policy stays a human decision.
It is deliberately different from the forecast gate in the model registry, which checks forecast quality, not what a recommendation does to stock and service.

Three kinds of outcome, kept apart:
- `invariants` are correctness conditions on the evaluation itself (finite non-negative quantities, identical demand across policies, stock
  conservation, a valid scenario role, a compatible evaluation version, enough scenarios). Any violation is a `fail`; missing information is
  `insufficient_evidence`; neither can pass silently.
- `criteria` are performance requirements the OWNER supplies in the config (there are no built-in standards: no service level, inventory cap or
  waste limit is universal, and the synthetic world cannot supply one). A criterion is judged on the bounds of the paired cluster bootstrap
  (`reco_stats.compare`), not on point estimates. A criterion that cannot be evaluated is `insufficient_evidence`, never `pass`.
- the overall status is `pass` only when every invariant holds and at least one criterion is configured and every configured criterion passes.
  A config with no criteria cannot pass: "no requirements" is not evidence.

Synthetic evaluation; a pass says nothing about a real pharmacy."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from . import reco_stats

EVAL_VERSION = 1
ALLOWED_ROLES = ("development", "validation")          # the sealed hold-out is never evaluated through this gate
TOLERANCE = 0.02                                        # results are rounded to 3 decimals; conservation is checked to this many units
CRITERIA = ("min_fill_gain", "max_inventory_increase_fraction", "max_expired_units_increase", "max_ci_halfwidth_fill")
CONFIG_KEYS = {"required_role", "min_clusters", "min_seeds", "min_cases", "cluster", "allow_legacy_version", "n_boot", *CRITERIA}
NON_NEGATIVE = ("demand", "unmet", "stockout_days", "mean_on_hand", "ending_on_hand", "units_ordered", "n_orders", "units_received")


def validate_config(config: Mapping[str, Any]) -> list[str]:
    """Problems with the config itself (an invalid config fails the gate before any data is looked at)."""
    problems = [f"unknown key {k!r}" for k in config if k not in CONFIG_KEYS]
    for k in ("min_clusters", "min_seeds", "min_cases"):
        v = config.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, int) or v < 1):
            problems.append(f"{k} must be a positive integer")
    for k in CRITERIA:
        v = config.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)):
            problems.append(f"{k} must be a finite number")
    for k in ("max_inventory_increase_fraction", "max_expired_units_increase", "max_ci_halfwidth_fill"):
        v = config.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v < 0:
            problems.append(f"{k} must not be negative")
    if config.get("cluster", "pair") not in reco_stats.CLUSTERS:
        problems.append(f"cluster must be one of {sorted(reco_stats.CLUSTERS)}")
    if config.get("required_role", "validation") not in ALLOWED_ROLES:
        problems.append(f"required_role must be one of {ALLOWED_ROLES}")
    if not any(config.get(k) is not None for k in CRITERIA):
        problems.append("no performance criterion configured (set at least one of: " + ", ".join(CRITERIA) + ")")
    return problems


def _inv(name: str, status: str, detail: str) -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def check_invariants(results: Mapping[str, Any], candidate: str, baseline: str, config: Mapping[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    version = results.get("eval_version")
    ok = version == EVAL_VERSION or (version is None and bool(config.get("allow_legacy_version")))
    out.append(_inv("evaluation_version", "pass" if ok else "fail",
                    f"results eval_version={version!r}, gate expects {EVAL_VERSION}" + ("" if ok else "; set allow_legacy_version only for results written before versioning")))
    role, need = results.get("role"), config.get("required_role", "validation")
    out.append(_inv("dataset_role", "pass" if role == need else "fail", f"results role={role!r}, required {need!r} (the sealed hold-out is never gated here)"))
    rows = results.get("cases") or []
    if not rows:
        return out + [_inv("cases_present", "insufficient_evidence", "no cases in the results")]
    names = set(rows[0].get("policies", {}))
    missing = [n for n in (candidate, baseline) if n not in names]
    if missing:
        return out + [_inv("policies_present", "insufficient_evidence", f"policies not in the results: {missing}")]
    problems: list[str] = []
    expiry = bool(results.get("expiry"))
    for i, r in enumerate(rows):
        pol = r.get("policies", {})
        demands = {pol[n].get("demand") for n in (candidate, baseline) if n in pol}
        if len(demands) != 1:
            problems.append(f"case {i}: policies were scored on different demand")
        for n in (candidate, baseline):
            p = pol.get(n)
            if p is None:
                problems.append(f"case {i}: no result for {n}"); continue
            for k in NON_NEGATIVE + (("expired_units",) if expiry else ()):
                v = p.get(k)
                if v is None or not isinstance(v, (int, float)) or not math.isfinite(v):
                    problems.append(f"case {i} {n}: {k} missing or not finite")
                elif v < 0:
                    problems.append(f"case {i} {n}: {k} negative")
            if isinstance(p.get("unmet"), (int, float)) and isinstance(p.get("demand"), (int, float)) and p["unmet"] > p["demand"] + TOLERANCE:
                problems.append(f"case {i} {n}: unmet demand exceeds demand")
            if expiry and all(isinstance(p.get(k), (int, float)) for k in ("demand", "unmet", "expired_units", "ending_on_hand", "units_received")):
                lhs = r.get("case_start_on_hand", 0) + p["units_received"]
                rhs = (p["demand"] - p["unmet"]) + p["expired_units"] + p["ending_on_hand"]
                if abs(lhs - rhs) > TOLERANCE:
                    problems.append(f"case {i} {n}: stock not conserved (start + received {lhs:.3f} != sold + expired + ending {rhs:.3f})")
        if len(problems) >= 10:
            problems.append("... further problems not listed"); break
    out.append(_inv("case_invariants", "fail" if problems else "pass", "; ".join(problems) if problems else f"{len(rows)} cases: finite, non-negative, same demand, conserved" if expiry else f"{len(rows)} cases: finite, non-negative, same demand"))
    cluster = config.get("cluster", "pair")
    keys = {reco_stats.CLUSTERS[cluster](r) for r in rows}
    seeds = {r["seed"] for r in rows}
    for name, have, key, default in (("scenario_coverage_cases", len(rows), "min_cases", None), ("scenario_coverage_clusters", len(keys), "min_clusters", reco_stats.MIN_CLUSTERS),
                                      ("scenario_coverage_seeds", len(seeds), "min_seeds", None)):
        need_n = config.get(key, default)
        if need_n is None:
            out.append(_inv(name, "pass", f"{have} (no minimum configured)")); continue
        out.append(_inv(name, "pass" if have >= need_n else "insufficient_evidence", f"{have} available, {need_n} required"))
    return out


def check_advisory_contract(advice: Mapping[str, Any]) -> list[str]:
    """Hard safety invariant of one recommendation: advisory only, human review required, a valid whole non-negative quantity, assumptions recorded."""
    problems = []
    if advice.get("advisory_only") is not True:
        problems.append("not marked advisory_only")
    if advice.get("requires_human_review") is not True:
        problems.append("does not require human review")
    q = advice.get("advised_qty")
    if isinstance(q, bool) or not isinstance(q, int) or q < 0:
        problems.append(f"advised_qty {q!r} is not a non-negative integer")
    if not advice.get("assumptions"):
        problems.append("no assumptions recorded")
    if not advice.get("reasons"):
        problems.append("no reasons recorded")
    return problems


def check_reproduced(first: Mapping[str, Any], second: Mapping[str, Any]) -> dict[str, str]:
    """Two runs of the same evaluation must agree case by case (a determinism check the caller performs by running it twice)."""
    a, b = first.get("cases") or [], second.get("cases") or []
    same = len(a) == len(b) and all(x == y for x, y in zip(a, b, strict=True))
    return _inv("reproducibility", "pass" if same else "fail", "identical per-case results" if same else "per-case results differ between runs")


def _criterion(name: str, status: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"name": name, "status": status, "detail": detail, **extra}


def evaluate_criteria(rows: Sequence[Mapping[str, Any]], candidate: str, baseline: str, config: Mapping[str, Any], expiry: bool) -> list[dict[str, Any]]:
    cluster, n_boot = config.get("cluster", "pair"), int(config.get("n_boot", 4000))
    out: list[dict[str, Any]] = []

    def cmp(metric: str) -> dict[str, Any]:
        return reco_stats.compare([dict(r) for r in rows], candidate, baseline, metric, cluster, n_boot=n_boot)

    if config.get("min_fill_gain") is not None:
        c = cmp("fill_rate")
        if c["ci"] is None:
            out.append(_criterion("min_fill_gain", "insufficient_evidence", f"only {c['n_clusters']} clusters", comparison=c))
        else:
            ok = c["ci"][0] >= config["min_fill_gain"]
            out.append(_criterion("min_fill_gain", "pass" if ok else "fail", f"fill gain lower bound {c['ci'][0]:+.4f} vs required >= {config['min_fill_gain']:+.4f} (estimate {c['estimate_a_minus_b']:+.4f})", comparison=c))
    if config.get("max_ci_halfwidth_fill") is not None:
        c = cmp("fill_rate")
        if c["ci"] is None:
            out.append(_criterion("max_ci_halfwidth_fill", "insufficient_evidence", f"only {c['n_clusters']} clusters", comparison=c))
        else:
            half = (c["ci"][1] - c["ci"][0]) / 2
            out.append(_criterion("max_ci_halfwidth_fill", "pass" if half <= config["max_ci_halfwidth_fill"] else "fail", f"interval half-width {half:.4f} vs allowed {config['max_ci_halfwidth_fill']:.4f}", comparison=c))
    if config.get("max_inventory_increase_fraction") is not None:
        c = cmp("mean_on_hand")
        base = sum(r["policies"][baseline]["mean_on_hand"] for r in rows) / len(rows)
        if c["ci"] is None or base <= 0:
            out.append(_criterion("max_inventory_increase_fraction", "insufficient_evidence", "no interval or no baseline inventory", comparison=c))
        else:
            frac = c["ci"][1] / base
            out.append(_criterion("max_inventory_increase_fraction", "pass" if frac <= config["max_inventory_increase_fraction"] else "fail",
                                  f"upper bound of the increase in mean units on hand is {frac:+.1%} of the baseline's {base:.1f} vs allowed {config['max_inventory_increase_fraction']:.1%}", comparison=c))
    if config.get("max_expired_units_increase") is not None:
        if not expiry:
            out.append(_criterion("max_expired_units_increase", "insufficient_evidence", "the results were produced without expiry; waste was not measured"))
        else:
            c = cmp("expired_units")
            if c["ci"] is None:
                out.append(_criterion("max_expired_units_increase", "insufficient_evidence", f"only {c['n_clusters']} clusters", comparison=c))
            else:
                out.append(_criterion("max_expired_units_increase", "pass" if c["ci"][1] <= config["max_expired_units_increase"] else "fail",
                                      f"upper bound of the increase in expired units per case {c['ci'][1]:+.4f} vs allowed {config['max_expired_units_increase']:.4f}", comparison=c))
    return out


def evaluate_gate(results: Mapping[str, Any], candidate: str, baseline: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """The full gate report. `status` is pass / fail / insufficient_evidence; `promotion` is always "not performed"."""
    base = {"candidate": candidate, "baseline": baseline, "promotion": "not performed: the gate only reports; adopting a policy requires a human decision",
            "results_role": results.get("role"), "n_cases": len(results.get("cases") or []), "config": dict(config)}
    bad = validate_config(config)
    if bad:
        return {**base, "status": "fail", "config_problems": bad, "invariants": [], "criteria": []}
    invariants = check_invariants(results, candidate, baseline, config)
    if any(i["status"] == "fail" for i in invariants):
        return {**base, "status": "fail", "invariants": invariants, "criteria": []}
    if any(i["status"] == "insufficient_evidence" for i in invariants):
        return {**base, "status": "insufficient_evidence", "invariants": invariants, "criteria": []}
    criteria = evaluate_criteria(results["cases"], candidate, baseline, config, bool(results.get("expiry")))
    statuses = {c["status"] for c in criteria}
    status = "fail" if "fail" in statuses else "insufficient_evidence" if "insufficient_evidence" in statuses or not criteria else "pass"
    return {**base, "status": status, "invariants": invariants, "criteria": criteria}
