"""The recommendation evaluation gate on synthetic result files: passing, failing, missing metrics, insufficient scenarios, invalid
thresholds, incompatible versions, safety invariants and reproducibility. No simulation, no database."""
import copy

import pandas as pd
import pytest

from pharmacortex import reco_gate as G
from pharmacortex.recommend import recommend
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate


def policy(demand=45.0, unmet=5.0, on_hand=10.0, start=10, received=40.0, expired=3.0):
    sold = demand - unmet
    return {"demand": demand, "unmet": unmet, "stockout_days": 2.0, "longest_stockout_days": 1.0, "mean_on_hand": on_hand, "ending_on_hand": start + received - sold - expired,
            "units_ordered": received, "n_orders": 4.0, "units_received": received, "expired_units": expired}


def results(n_clusters=40, cand_kw=None, base_kw=None, role="validation", expiry=True, version=G.EVAL_VERSION):
    """cand_kw / base_kw override policy() arguments, so the stock identity stays consistent unless a test breaks it on purpose."""
    rows = []
    for c in range(n_clusters):
        rows.append({"seed": 1 + c % 3, "loc": f"L{c}", "med": f"M{c}", "supplier": f"S{c % 4}", "case_start_on_hand": 10,
                     "policies": {"cand": policy(**{"unmet": 2.0 + (c % 7) * 0.3, "on_hand": 12.0, **(cand_kw or {})}),
                                  "base": policy(**{"unmet": 8.0 + (c % 5) * 0.4, "on_hand": 10.0, **(base_kw or {})})}})
    out = {"role": role, "expiry": expiry, "cases": rows}
    if version is not None:
        out["eval_version"] = version
    return out


CONFIG = {"min_fill_gain": 0.0, "max_inventory_increase_fraction": 0.5, "max_expired_units_increase": 1.0}


def run(res, config=None, **kw):
    return G.evaluate_gate(res, "cand", "base", CONFIG if config is None else config, **kw)


def statuses(report, group):
    return {x["name"]: x["status"] for x in report[group]}


def test_a_clearly_better_candidate_within_the_owners_limits_passes_and_never_promotes():
    r = run(results())
    assert r["status"] == "pass" and all(s == "pass" for s in statuses(r, "invariants").values()) and set(statuses(r, "criteria")) == {"min_fill_gain", "max_inventory_increase_fraction", "max_expired_units_increase"}
    assert r["promotion"].startswith("not performed")


def test_exceeding_the_owners_inventory_limit_fails_even_when_service_improves():
    r = run(results(), {**CONFIG, "max_inventory_increase_fraction": 0.05})
    assert r["status"] == "fail" and statuses(r, "criteria")["max_inventory_increase_fraction"] == "fail" and statuses(r, "criteria")["min_fill_gain"] == "pass"


def test_a_candidate_that_is_not_better_fails_the_service_criterion():
    r = run(results(cand_kw={"unmet": 14.0}), {"min_fill_gain": 0.0})
    assert r["status"] == "fail" and statuses(r, "criteria")["min_fill_gain"] == "fail"


def test_waste_limit_fails_when_the_candidate_expires_more():
    r = run(results(cand_kw={"expired": 9.0, "received": 60.0}), {**CONFIG, "max_expired_units_increase": 1.0})
    assert r["status"] == "fail" and statuses(r, "criteria")["max_expired_units_increase"] == "fail"


def test_a_waste_criterion_without_expiry_results_is_insufficient_not_a_pass():
    res = results(expiry=False)
    r = run(res, {"min_fill_gain": 0.0, "max_expired_units_increase": 1.0})
    assert r["status"] == "insufficient_evidence" and statuses(r, "criteria")["max_expired_units_increase"] == "insufficient_evidence"


def test_too_few_scenarios_is_insufficient_evidence():
    r = run(results(n_clusters=G.reco_stats.MIN_CLUSTERS - 1))
    assert r["status"] == "insufficient_evidence" and statuses(r, "invariants")["scenario_coverage_clusters"] == "insufficient_evidence" and r["criteria"] == []
    assert run(results(), {**CONFIG, "min_seeds": 5})["status"] == "insufficient_evidence"
    assert run(results(), {**CONFIG, "min_cases": 1000})["status"] == "insufficient_evidence"


def test_the_uncertainty_requirement_is_enforced():
    assert run(results(), {"min_fill_gain": 0.0, "max_ci_halfwidth_fill": 1e-9})["status"] == "fail"
    assert run(results(), {"min_fill_gain": 0.0, "max_ci_halfwidth_fill": 0.5})["status"] == "pass"


def test_missing_metrics_never_pass():
    res = results()
    del res["cases"][3]["policies"]["cand"]["mean_on_hand"]
    r = run(res)
    assert r["status"] == "fail" and "mean_on_hand missing" in str(r["invariants"])
    res = results()
    del res["cases"][7]["policies"]["cand"]
    assert run(res)["status"] == "fail"                       # one case without a result for the candidate
    res = results()
    del res["cases"][0]["policies"]["cand"]
    assert run(res)["status"] == "insufficient_evidence"      # the policy is absent from the results altogether
    assert run({"role": "validation", "eval_version": G.EVAL_VERSION, "cases": []})["status"] == "insufficient_evidence"
    assert G.evaluate_gate(results(), "nope", "base", CONFIG)["status"] == "insufficient_evidence"


@pytest.mark.parametrize("config, fragment", [
    ({}, "no performance criterion"),
    ({"min_fill_gain": "high"}, "must be a finite number"),
    ({"min_fill_gain": float("nan")}, "must be a finite number"),
    ({"min_fill_gain": True}, "must be a finite number"),
    ({"max_inventory_increase_fraction": -0.1}, "must not be negative"),
    ({"min_fill_gain": 0.0, "min_clusters": 0}, "positive integer"),
    ({"min_fill_gain": 0.0, "cluster": "day"}, "cluster must be"),
    ({"min_fill_gain": 0.0, "required_role": "holdout"}, "required_role"),
    ({"min_fill_gain": 0.0, "mystery": 1}, "unknown key"),
])
def test_invalid_thresholds_fail_before_any_data_is_considered(config, fragment):
    r = run(results(), config)
    assert r["status"] == "fail" and any(fragment in p for p in r["config_problems"]) and r["invariants"] == []


def test_a_config_without_criteria_can_never_pass():
    assert run(results(), {})["status"] == "fail"
    assert G.validate_config({"min_clusters": 5})            # requirements about coverage alone are not performance requirements


def test_incompatible_or_missing_evaluation_version_fails_unless_legacy_is_explicitly_allowed():
    assert run(results(version=G.EVAL_VERSION + 1))["status"] == "fail"
    assert run(results(version=None))["status"] == "fail"
    assert run(results(version=None), {**CONFIG, "allow_legacy_version": True})["status"] == "pass"


def test_dataset_role_must_match_and_the_holdout_is_never_gated():
    assert run(results(role="development"))["status"] == "fail"
    assert run(results(role="development"), {**CONFIG, "required_role": "development"})["status"] == "pass"
    assert run(results(role="holdout"), {**CONFIG, "required_role": "development"})["status"] == "fail"


@pytest.mark.parametrize("mutate, fragment", [
    (lambda c: c["policies"]["cand"].update(mean_on_hand=-1.0), "mean_on_hand negative"),
    (lambda c: c["policies"]["cand"].update(unmet=99.0), "unmet demand exceeds demand"),
    (lambda c: c["policies"]["cand"].update(demand=50.0), "different demand"),
    (lambda c: c["policies"]["base"].update(ending_on_hand=1000.0), "stock not conserved"),
    (lambda c: c["policies"]["cand"].update(unmet=float("inf")), "not finite"),
    (lambda c: c["policies"]["cand"].update(expired_units=-2.0), "expired_units negative"),
])
def test_violated_safety_invariants_fail_the_gate(mutate, fragment):
    res = results()
    mutate(res["cases"][5])
    r = run(res)
    assert r["status"] == "fail" and any(fragment in i["detail"] for i in r["invariants"]) and r["criteria"] == []


def test_the_report_is_reproducible_and_reproduction_is_checkable():
    a, b = results(), copy.deepcopy(results())
    assert run(a) == run(b)
    assert G.check_reproduced(a, b)["status"] == "pass"
    b["cases"][2]["policies"]["cand"]["unmet"] += 0.5
    assert G.check_reproduced(a, b)["status"] == "fail"


def test_the_advisory_contract_accepts_real_recommendations_and_rejects_violations():
    snap = Snapshot(generate(seed=5, n_meds=4, days=300, slow_movers=1), pd.Timestamp("2025-01-01") + pd.Timedelta(days=250))
    for trigger in ("lead_only", "review_aware"):
        assert G.check_advisory_contract(recommend(snap, "LOC-A", "MED-001", trigger=trigger)) == []
    good = recommend(snap, "LOC-A", "MED-001")
    assert "does not require human review" in G.check_advisory_contract({**good, "requires_human_review": False})
    assert "not marked advisory_only" in G.check_advisory_contract({k: v for k, v in good.items() if k != "advisory_only"})
    assert any("non-negative integer" in p for p in G.check_advisory_contract({**good, "advised_qty": -3}))
    assert any("non-negative integer" in p for p in G.check_advisory_contract({**good, "advised_qty": 2.5}))
    assert any("no assumptions" in p for p in G.check_advisory_contract({**good, "assumptions": []}))


# ---- command line -----------------------------------------------------------------------------------------------------------------------

def test_the_command_line_reports_with_distinct_exit_codes_and_writes_the_report(tmp_path, capsys):
    import importlib.util
    import json
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("reco_gate_cli", Path(__file__).resolve().parents[1] / "experiments" / "reco_gate.py")
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    res, cfg, out = tmp_path / "r.json", tmp_path / "c.json", tmp_path / "report.json"
    res.write_text(json.dumps(results())); cfg.write_text(json.dumps(CONFIG))
    argv = [str(res), "--candidate", "cand", "--baseline", "base", "--config", str(cfg), "--out", str(out)]
    assert cli.main(argv) == 0 and json.loads(out.read_text())["status"] == "pass" and "never promotes" not in capsys.readouterr().out
    res.write_text(json.dumps(results(n_clusters=5)))
    assert cli.main(argv) == 2
    res.write_text(json.dumps(results(cand_kw={"unmet": 14.0})))
    cfg.write_text(json.dumps({"min_fill_gain": 0.0}))
    assert cli.main(argv) == 1
    res.write_text(json.dumps(results())); second = tmp_path / "second.json"
    changed = results(); changed["cases"][0]["policies"]["cand"]["unmet"] += 1.0
    second.write_text(json.dumps(changed)); cfg.write_text(json.dumps(CONFIG))
    assert cli.main([*argv, "--reproduced", str(second)]) == 1
