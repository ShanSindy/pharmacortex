"""Guards the hold-out / recommendation-policy contract in evals/VERSIONING.md: changing the default policy, the frozen advice cases or the
experimental policy's reach must be a deliberate, versioned decision, not a side effect."""
import inspect
import json
import re
from pathlib import Path

from pharmacortex import reco_eval
from pharmacortex.recommend import TRIGGERS, recommend

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = json.loads((ROOT / "evals" / "policy_registry.json").read_text(encoding="utf-8"))


def test_the_registered_default_is_the_default_of_recommend():
    assert inspect.signature(recommend).parameters["trigger"].default == REGISTRY["default_policy"] == "lead_only"
    assert set(REGISTRY["policies"]) == set(TRIGGERS)
    # a candidate is a registered policy, or a service-factor variant "<policy>_z<z>" of one (the exploratory sweep; never the default)
    base = lambda name: re.sub(r"_z\d+(\.\d+)?$", "", name)   # noqa: E731
    assert {base(n) for n in reco_eval.CANDIDATES} <= set(REGISTRY["policies"])
    assert inspect.signature(recommend).parameters["service_z"].default is None


def test_each_frozen_holdout_is_registered_with_its_advice_case_count():
    for name, entry in REGISTRY["holdouts"].items():
        data = json.loads((ROOT / "evals" / name / "cases.json").read_text(encoding="utf-8"))
        cases = data["cases"] if isinstance(data, dict) and "cases" in data else data
        assert sum(1 for c in cases if c.get("kind") == "advice") == entry["advice_cases"], name
        assert entry["policy"] == REGISTRY["default_policy"]
    on_disk = {p.name for p in (ROOT / "evals").iterdir() if p.is_dir() and (p / "cases.json").exists()}
    assert on_disk == set(REGISTRY["holdouts"]), "a hold-out version exists that the registry does not know (or the reverse)"


def test_the_experimental_policy_has_no_hold_out_expectations_and_is_not_used_by_the_application():
    assert REGISTRY["policies"]["review_aware"]["advice_expectations_in"] == []
    for path in (ROOT / "src" / "pharmacortex").rglob("*.py"):
        if path.name in {"recommend.py", "reco_eval.py", "reco_explain.py"}:      # reco_explain only describes a trigger it is given; its default is lead_only and it labels review_aware experimental
            continue
        assert not re.search(r"review_aware|trigger\s*=", path.read_text(encoding="utf-8")), f"{path.name} uses a non-default recommendation trigger"
