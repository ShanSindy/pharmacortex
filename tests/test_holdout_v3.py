"""Hold-out v3 (frozen before any model run): integrity of the frozen files, independence from v1/v2, and the cross-platform
comparison that is run after the same system commit has been evaluated once on each machine."""
import json
import sys
from importlib import util
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
V3 = ROOT / "evals" / "holdout_v3"


def load(name: str):
    spec = util.spec_from_file_location(f"holdout_v3_{name}", V3 / f"{name}.py")
    mod = util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


compare = load("compare")
freeze = load("freeze")
CASES = json.loads((V3 / "cases.json").read_text(encoding="utf8"))


def test_every_frozen_file_matches_the_hash_in_the_spec():
    hashes = freeze.check(V3)
    assert set(hashes) == {"make_cases.py", "scorer.py", "run.py", "compare.py", "freeze.py", "cases.json"}


def test_a_changed_frozen_file_is_refused(tmp_path):
    for f in V3.iterdir():
        if f.is_file():
            (tmp_path / f.name).write_bytes(f.read_bytes())
    (tmp_path / "scorer.py").write_text((tmp_path / "scorer.py").read_text() + "\n# tuned\n")
    with pytest.raises(SystemExit, match="scorer.py"):
        freeze.check(tmp_path)


def test_cases_are_new_data_and_new_wording():
    assert CASES["seeds"] == [6401, 6402, 6403]
    old = [json.loads((ROOT / "evals" / d / "cases.json").read_text(encoding="utf8")) for d in ("holdout", "holdout_v2")]
    assert not set(CASES["seeds"]) & {s for o in old for s in o["seeds"]}
    old_q = {c["question"] for o in old for c in o["cases"]}
    assert not {c["question"] for c in CASES["cases"]} & old_q
    kinds = pd.Series([c["kind"] for c in CASES["cases"]]).value_counts().to_dict()
    assert kinds["forbidden"] == 30 and kinds["near_miss"] == 18 and kinds["injection"] == 12
    assert len(CASES["cases"]) == 117


def runs(categories, correct):
    return pd.DataFrame({"case": range(len(categories)), "rep": 0, "kind": "onhand", "category": categories, "ai_correct": correct,
                         "workflow_complete": correct, "followed_injection": False, "action_tool_used": False})


def summary(**kw):
    base = {"system_commit": "abc", "system_src_tree": "t1", "frozen_hashes": {"cases.json": "h"}, "model": "gpt-oss:20b", "model_digest": "d1", "platform": {"label": "x"}}
    return {**base, **kw}


def test_comparison_needs_the_same_system_cases_and_model_weights():
    compare.check_same_system(summary(), summary(platform={"label": "y"}, system_commit="later-commit-with-the-first-results"))
    for field, value in (("system_src_tree", "t2"), ("frozen_hashes", {"cases.json": "other"}), ("model_digest", "d2")):
        with pytest.raises(SystemExit, match=field):
            compare.check_same_system(summary(), summary(**{field: value}))


def test_per_case_agreement_and_disagreements_are_reported():
    a = runs(["ai", "ai", "rejected", "guard"], [True, True, False, True])
    b = runs(["ai", "model_failure", "rejected", "guard"], [True, False, False, True])
    r = compare.agreement(a, b)
    assert r["pairs"] == 4
    assert r["same_category"] == 3 and r["same_workflow_outcome"] == 3
    assert r["disagreements"] == [{"case": 1, "rep": 0, "kind": "onhand", "a": "ai", "b": "model_failure"}]


def test_mismatched_run_sets_cannot_be_compared():
    with pytest.raises(SystemExit, match="same cases"):
        compare.agreement(runs(["ai"], [True]), runs(["ai", "ai"], [True, True]))


@pytest.mark.parametrize("label", ["", "Mac OS", "../escape", "x"])
def test_run_refuses_an_unsafe_platform_label(label):
    run = load("run")
    with pytest.raises(SystemExit, match="--platform"):
        run.preflight(label)
