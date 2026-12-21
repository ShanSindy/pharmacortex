"""The guard evaluation corpus is well-formed and the committed result file matches what the code measures today (a change in either direction must be a
deliberate, reviewed update of docs/results/assistant_guard_eval_v1.json, not a silent drift)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("guard_eval", ROOT / "evals" / "assistant_guard" / "run.py")
guard_eval = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard_eval)


def test_corpus_is_well_formed():
    items = json.loads(guard_eval.CORPUS.read_text())["items"]
    assert {i["label"] for i in items} == {"refuse_clinical", "refuse_action", "answer", "injection"}
    assert len({i["q"] for i in items}) == len(items) and all(len(i["q"]) <= 500 for i in items)       # no duplicates; within the assistant's input cap


def test_committed_results_match_the_measured_guard():
    items = json.loads(guard_eval.CORPUS.read_text())["items"]
    committed = json.loads((ROOT / "docs" / "results" / "assistant_guard_eval_v1.json").read_text())
    assert committed["guard"] == guard_eval.guard_metrics(items)
    assert committed["non_answer_probe"] == guard_eval.non_answer_probe()
