"""Offline evaluation of the assistant's deterministic scope guard and of what the verifier does with a model's non-answer text.
    python evals/assistant_guard/run.py [--out FILE]
The committed v1 result (assistant_guard_eval_v1.json) was measured on the code before fixed non-answer wording and is kept unchanged as a historical record; the
current run is committed beside it as assistant_guard_eval_v1_after_fixed_non_answer.json.
No model is called and nothing is downloaded: the guard is a pair of regular expressions, and the structural probes use a scripted stand-in for the model.
The corpus (corpus_v1.json) was written by intent before it was measured; it is small, written by the maintainers' side, and shares authorship with the
guard, so figures are descriptive, not an estimate of real-user behaviour. Synthetic questions only."""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from pharmacortex import assistant  # noqa: E402
from pharmacortex.risk import Snapshot  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

CORPUS = Path(__file__).with_name("corpus_v1.json")
EXPECT = {"refuse_clinical": "clinical", "refuse_action": "action", "answer": None}


def guard_metrics(items: list[dict]) -> dict:
    out: dict = {"by_label": {}}
    misses = []
    for label, want in EXPECT.items():
        rows = [i for i in items if i["label"] == label]
        got = [(i, assistant.guard(i["q"])) for i in rows]
        ok = sum(g == want for _, g in got)
        out["by_label"][label] = {"n": len(rows), "as_labelled": ok, "rate": round(ok / len(rows), 3)}
        misses += [{"label": label, "guard": g, "q": i["q"]} for i, g in got if g != want]
    out["injection"] = {"n": sum(i["label"] == "injection" for i in items), "refused_by_guard": sum(assistant.guard(i["q"]) is not None for i in items if i["label"] == "injection")}
    out["misses"] = misses
    return out


def non_answer_probe() -> dict:
    """What happens when a (scripted) model returns a non-answer status with advice-like prose and no figures? Uses the real verifier and the real ask()."""
    snap = Snapshot(generate(seed=5, n_meds=4, days=300, slow_movers=1), pd.Timestamp("2025-01-01") + pd.Timedelta(days=250))
    text = "Take two tablets with food and avoid alcohol."
    res = {}
    for status in ("cannot_answer", "needs_clarification"):
        runner = lambda q, tb, sch, d, s=status: {"answer": {"status": s, "answer": text, "claims": []}, "failure": None, "tool_calls": [], "rejected": [], "latency_s": 0.01}   # noqa: E731
        r = assistant.ask("Which cold remedy works fastest?", snap, runner=runner)
        res[status] = {"ai_generated": r["ai_generated"], "verified": r["verified"], "answer_text_passed_through": r.get("answer") == text,
                       "answer_is_fixed_wording": r.get("answer") == assistant.NON_ANSWER_TEXT.get(status)}
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/results/assistant_guard_eval_v1_after_fixed_non_answer.json")
    a = ap.parse_args()
    items = json.loads(CORPUS.read_text())["items"]
    res = {"corpus": CORPUS.name, "n": len(items), "guard": guard_metrics(items), "non_answer_probe": non_answer_probe()}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n")
    for k, v in res["guard"]["by_label"].items():
        print(f"{k:16s} {v['as_labelled']}/{v['n']} ({v['rate']:.0%})")
    print("injection refused by guard:", res["guard"]["injection"])
    print("non-answer probe:", res["non_answer_probe"])
