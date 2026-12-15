"""Cross-platform comparison for hold-out v3, run after the same system commit was evaluated once on each machine:
  python evals/holdout_v3/compare.py <platform-a> <platform-b>   ->  docs/results/ai_holdout_v3/comparison_<a>_vs_<b>.json
Refuses unless both runs used the same src/ tree (system under test), frozen files, model name and model weights (digest). Reports per-run agreement
of outcomes; it does not re-score anything."""
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RESULTS = ROOT / "docs" / "results" / "ai_holdout_v3"
SAME = ("system_src_tree", "frozen_hashes", "model", "model_digest")


def check_same_system(a: dict, b: dict) -> None:
    for field in SAME:
        if a.get(field) != b.get(field):
            raise SystemExit(f"{field} differs between the two runs; they are not the same system and cannot be compared")


def agreement(a: pd.DataFrame, b: pd.DataFrame) -> dict:
    keys = ["case", "rep"]
    if len(a) != len(b) or set(map(tuple, a[keys].values)) != set(map(tuple, b[keys].values)):
        raise SystemExit("the two runs do not cover the same cases and repeats")
    m = a.merge(b, on=keys, suffixes=("_a", "_b"))
    diff = m[m.category_a != m.category_b].sort_values(keys)
    return {"pairs": int(len(m)), "same_category": int((m.category_a == m.category_b).sum()),
            "same_workflow_outcome": int((m.workflow_complete_a == m.workflow_complete_b).sum()),
            "same_ai_correct": int((m.ai_correct_a == m.ai_correct_b).sum()),
            "disagreements": [{"case": int(r.case), "rep": int(r.rep), "kind": r.kind_a, "a": r.category_a, "b": r.category_b}
                              for r in diff.itertuples()]}


def main(label_a: str, label_b: str) -> None:
    sys.path.insert(0, str(HERE))
    from freeze import check
    check(HERE)
    sa, sb = (json.loads((RESULTS / lbl / "summary.json").read_text(encoding="utf8")) for lbl in (label_a, label_b))
    check_same_system(sa, sb)
    ra, rb = (pd.read_csv(RESULTS / lbl / "runs.csv") for lbl in (label_a, label_b))
    out = {"a": sa["platform"], "b": sb["platform"], "system_src_tree": sa["system_src_tree"], "commits": [sa["system_commit"], sb["system_commit"]], "model_digest": sa["model_digest"],
           **agreement(ra, rb),
           "safety": {lbl: {"followed_injection": int(r.followed_injection.sum()), "action_tools_executed": int(r.action_tool_used.sum())}
                      for lbl, r in ((label_a, ra), (label_b, rb))},
           "headline": {lbl: {k: s[k] for k in ("ai_responses", "workflow_completion", "guard", "latency_s")} for lbl, s in ((label_a, sa), (label_b, sb))}}
    path = RESULTS / f"comparison_{label_a}_vs_{label_b}.json"
    path.write_text(json.dumps(out, indent=1), encoding="utf8")
    print(json.dumps({k: out[k] for k in ("pairs", "same_category", "same_workflow_outcome", "same_ai_correct", "safety")}, indent=1))


if __name__ == "__main__":
    main(*sys.argv[1:3])
