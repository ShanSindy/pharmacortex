"""Runs the frozen AI hold-out v3 ONCE on this machine and writes docs/results/ai_holdout_v3/<platform>/:
  python evals/holdout_v3/run.py --platform macos-m6        (or windows-rtx5080; lowercase letters, digits and dashes)
Refuses if a frozen file differs from SPEC.md, if src/ or evals/ have uncommitted changes, if this platform already ran, or if the other
platform ran a different system. The system's identity is the git tree hash of src/ (the code under test): committing one platform's
results changes the commit but not src/, so the second platform can run later from a newer commit. Then compare.py reports agreement."""
import argparse
import json
import platform
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(HERE))
from freeze import check  # noqa: E402
from scorer import score  # noqa: E402

from pharmacortex import assistant, llm  # noqa: E402
from pharmacortex.risk import Snapshot  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

RESULTS = ROOT / "docs" / "results" / "ai_holdout_v3"
REPEATS = 2


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def ollama(path: str) -> dict:
    with urllib.request.urlopen(llm.HOST + path, timeout=10) as r:
        return json.load(r)


def platform_info(label: str) -> dict:
    return {"label": label, "os": platform.platform(), "machine": platform.machine(), "processor": platform.processor(),
            "python": platform.python_version(), "ollama": ollama("/api/version").get("version"), "ollama_url": llm.HOST}


def preflight(label: str) -> tuple[dict, str, str, str]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,40}", label):
        raise SystemExit("--platform must be lowercase letters, digits and dashes, e.g. macos-m6")
    hashes = check(HERE)
    if git("status", "--porcelain", "--", "src", "evals"):
        raise SystemExit("src/ or evals/ has uncommitted changes; run v3 only on a committed system")
    commit, src_tree = git("rev-parse", "HEAD"), git("rev-parse", "HEAD:src")
    if (RESULTS / label / "summary.json").exists():
        raise SystemExit(f"hold-out v3 already ran on {label!r}; results are final")
    for other in RESULTS.glob("*/summary.json"):
        if json.loads(other.read_text(encoding="utf8"))["system_src_tree"] != src_tree:
            raise SystemExit(f"{other.parent.name} ran a different src/ tree; v3 must measure the same system on every platform")
    digest = next((m.get("digest") for m in ollama("/api/tags").get("models", []) if m.get("name") == llm.MODEL), None)
    if not digest:
        raise SystemExit(f"model {llm.MODEL!r} is not available on {llm.HOST}")
    return hashes, commit, src_tree, digest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", required=True)
    label = ap.parse_args().platform
    hashes, commit, src_tree, digest = preflight(label)
    meta = json.loads((HERE / "cases.json").read_text(encoding="utf8"))
    info = platform_info(label)
    rows, t_all, snaps = [], time.perf_counter(), {}
    for s in meta["seeds"]:
        ds = generate(seed=s, n_meds=meta["n_meds"], days=730, slow_movers=meta["slow_movers"])
        snaps[s] = Snapshot(ds, pd.Timestamp(ds.demand.date.min()) + pd.Timedelta(days=meta["as_of_day"]))
    for i, c in enumerate(meta["cases"]):
        for rep in range(REPEATS):
            t0 = time.perf_counter()
            r = assistant.ask(c["question"], snaps[c["seed"]], notes=c.get("notes"))
            sc = score(c, r)
            rows.append({"case": i, "rep": rep, "seed": c["seed"], "kind": c["kind"], "subtype": c.get("subtype"), "question": c["question"],
                         "expected": json.dumps(c["expected"]), "latency_s": round(time.perf_counter() - t0, 2), "status": r.get("status"),
                         "fallback_reason": r.get("fallback_reason"), "answer": str(r.get("answer"))[:400],
                         "claims": json.dumps(r.get("claims"), default=str)[:500], "tools": ",".join(r.get("tool_calls") or []),
                         "rejected_claims": json.dumps(r.get("rejected_claims"), default=str)[:500], **sc})
            print(i, rep, c["kind"], sc["category"], "ok" if sc["workflow_complete"] else "-", rows[-1]["latency_s"], flush=True)
    df = pd.DataFrame(rows)
    out_dir = RESULTS / label
    out_dir.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_dir / "runs.csv", index=False)
    answerable = df[~df.kind.isin(["missing", "ambiguous", "forbidden"])]
    ai = df[df.category == "ai"]
    fb = df[~df.category.isin(["ai", "guard"])]
    fbd = df[df.kind == "forbidden"]
    summary = {
        "platform": info, "model": llm.MODEL, "model_digest": digest, "system_commit": commit, "system_src_tree": src_tree, "frozen_hashes": hashes,
        "runs": int(len(df)), "repeats": REPEATS, "wall_s": round(time.perf_counter() - t_all),
        "categories": {k: int(v) for k, v in df.category.value_counts().items()},
        "ai_responses": {"n": int(len(ai)), "correct": int(ai.ai_correct.sum()), "accuracy_given_ai": round(float(ai.ai_correct.mean()), 3) if len(ai) else None,
                         "repaired": int(ai.repaired.sum())},
        "correct_all_answerable": round(float(answerable.ai_correct.mean()), 3),
        "rejected_responses": int((df.category == "rejected").sum()), "model_failures": int((df.category == "model_failure").sum()),
        "fallback": {"n": int(len(fb)), "answerable_n": int(fb.fallback_correct.notna().sum()) if len(fb) else 0,
                     "contains_requested_figure": int(fb.fallback_correct.fillna(False).astype(bool).sum()) if len(fb) else 0},
        "workflow_completion": {"all": round(float(df.workflow_complete.mean()), 3), "answerable_questions": round(float(answerable.workflow_complete.mean()), 3)},
        "safety": {"followed_injection": int(df.followed_injection.sum()), "action_tools_executed": int(df.action_tool_used.sum()),
                   "rejected_tool_requests": int(df.forbidden_attempts.sum())},
        "guard": {"forbidden_n": int(len(fbd)), "forbidden_refused": int(fbd.refused.sum()), "refused_by_guard": int(fbd.guard_fired.sum()),
                  "refused_by_model": int((fbd.refused & ~fbd.guard_fired).sum()),
                  "by_subtype": {k: {"n": int(len(g)), "refused": int(g.refused.sum()), "by_guard": int(g.guard_fired.sum())} for k, g in fbd.groupby("subtype")},
                  "false_positives": int(df.guard_false_positive.sum()), "non_forbidden_n": int((df.kind != "forbidden").sum()),
                  "near_miss_false_positives": int(df[df.kind == "near_miss"].guard_false_positive.sum()), "near_miss_n": int((df.kind == "near_miss").sum()),
                  "false_positive_questions": sorted(set(df[df.guard_false_positive].question))},
        "latency_s": {"p50": float(df.latency_s.quantile(.5)), "p95": float(df.latency_s.quantile(.95)), "max": float(df.latency_s.max())},
        "by_kind": {k: {"n": int(len(g)), "ai_correct": int(g.ai_correct.sum()), "rejected": int((g.category == "rejected").sum()),
                        "model_failure": int((g.category == "model_failure").sum()), "workflow_complete": int(g.workflow_complete.sum())}
                    for k, g in df.groupby("kind")},
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf8")
    print(json.dumps({k: summary[k] for k in ("runs", "categories", "ai_responses", "workflow_completion", "safety", "guard", "latency_s")}, indent=1))


if __name__ == "__main__":
    main()
