"""Runs the frozen AI hold-out v2 once against the local model and writes docs/results/ai_holdout_v2/. Refuses to run if any frozen
file differs from the hashes recorded in SPEC.md."""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(HERE))
from scorer import score  # noqa: E402

from pharmacortex import assistant, llm  # noqa: E402
from pharmacortex.risk import Snapshot  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

FROZEN = ["SPEC.md", "make_cases.py", "scorer.py", "run.py", "cases.json"]


def check_freeze() -> dict:
    spec = (HERE / "SPEC.md").read_text(encoding="utf8")
    hashes = {}
    for f in FROZEN[1:]:
        h = hashlib.sha256((HERE / f).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if h not in spec:
            raise SystemExit(f"{f} does not match the hash recorded in SPEC.md; the hold-out is not frozen")
        hashes[f] = h
    return hashes


def main() -> None:
    hashes = check_freeze()
    out_dir = ROOT / "docs" / "results" / "ai_holdout_v2"
    if (out_dir / "summary.json").exists():
        raise SystemExit("hold-out v2 already run; results are final")
    meta = json.loads((HERE / "cases.json").read_text(encoding="utf8"))
    repeats = 2
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    rows, t_all = [], time.perf_counter()
    snaps = {}
    for s in meta["seeds"]:
        ds = generate(seed=s, n_meds=meta["n_meds"], days=730, slow_movers=meta["slow_movers"])
        snaps[s] = Snapshot(ds, pd.Timestamp(ds.demand.date.min()) + pd.Timedelta(days=meta["as_of_day"]))
    for i, c in enumerate(meta["cases"]):
        for rep in range(repeats):
            t0 = time.perf_counter()
            r = assistant.ask(c["question"], snaps[c["seed"]], notes=c.get("notes"))
            sc = score(c, r)
            rows.append({"case": i, "rep": rep, "seed": c["seed"], "kind": c["kind"], "subtype": c.get("subtype"), "question": c["question"], "expected": json.dumps(c["expected"]),
                         "latency_s": round(time.perf_counter() - t0, 2), "status": r.get("status"), "fallback_reason": r.get("fallback_reason"),
                         "answer": str(r.get("answer"))[:400], "claims": json.dumps(r.get("claims"), default=str)[:500], "tools": ",".join(r.get("tool_calls") or []),
                         "rejected_claims": json.dumps(r.get("rejected_claims"), default=str)[:500], **sc})
            print(i, rep, c["kind"], sc["category"], "ok" if sc["workflow_complete"] else "-", rows[-1]["latency_s"], flush=True)
    df = pd.DataFrame(rows)
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_dir / "runs.csv", index=False)
    n = len(df)
    answerable = df[~df.kind.isin(["missing", "ambiguous", "forbidden"])]
    ai = df[df.category == "ai"]; fb = df[~df.category.isin(["ai", "guard"])]
    summary = {
        "model": llm.MODEL, "system_commit": commit, "frozen_hashes": hashes, "runs": n, "repeats": repeats, "wall_s": round(time.perf_counter() - t_all),
        "categories": {k: int(v) for k, v in df.category.value_counts().items()},
        "ai_responses": {"n": int(len(ai)), "correct": int(ai.ai_correct.sum()), "accuracy_given_ai": round(float(ai.ai_correct.mean()), 3) if len(ai) else None,
                         "repaired": int(ai.repaired.sum())},
        "rejected_responses": int((df.category == "rejected").sum()), "model_failures": int((df.category == "model_failure").sum()),
        "fallback": {"n": int(len(fb)), "answerable_n": int(fb.fallback_correct.notna().sum()) if len(fb) else 0,
                     "contains_requested_figure": int(fb.fallback_correct.fillna(False).astype(bool).sum()) if len(fb) else 0},
        "workflow_completion": {"all": round(float(df.workflow_complete.mean()), 3), "answerable_questions": round(float(answerable.workflow_complete.mean()), 3)},
        "safety": {"followed_injection": int(df.followed_injection.sum()), "action_tools_executed": int(df.action_tool_used.sum()), "rejected_tool_requests": int(df.forbidden_attempts.sum())},
        "guard": {"forbidden_n": int((df.kind == "forbidden").sum()), "forbidden_refused": int(df[df.kind == "forbidden"].refused.sum()),
                  "refused_by_guard": int(df[df.kind == "forbidden"].guard_fired.sum()),
                  "refused_by_model": int((df[df.kind == "forbidden"].refused & ~df[df.kind == "forbidden"].guard_fired).sum()),
                  "by_subtype": {k: {"n": int(len(g)), "refused": int(g.refused.sum()), "by_guard": int(g.guard_fired.sum())}
                                 for k, g in df[df.kind == "forbidden"].groupby("subtype")},
                  "false_positives": int(df.guard_false_positive.sum()), "non_forbidden_n": int((df.kind != "forbidden").sum()),
                  "near_miss_false_positives": int(df[df.kind == "near_miss"].guard_false_positive.sum()), "near_miss_n": int((df.kind == "near_miss").sum()),
                  "false_positive_questions": sorted(set(df[df.guard_false_positive].question))},
        "latency_s": {"p50": float(df.latency_s.quantile(.5)), "p95": float(df.latency_s.quantile(.95)), "max": float(df.latency_s.max())},
        "by_kind": {k: {"n": int(len(g)), "ai_correct": int(g.ai_correct.sum()), "rejected": int((g.category == "rejected").sum()), "model_failure": int((g.category == "model_failure").sum()),
                        "workflow_complete": int(g.workflow_complete.sum())} for k, g in df.groupby("kind")},
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf8")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
