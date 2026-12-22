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


def _load(name):
    return json.loads((ROOT / "docs" / "results" / name).read_text())


def test_guard_results_match_the_measured_guard_in_both_records():
    items = json.loads(guard_eval.CORPUS.read_text())["items"]
    measured = guard_eval.guard_metrics(items)
    assert _load("assistant_guard_eval_v1.json")["guard"] == measured          # the guard itself was not changed by the non-answer fix
    assert _load("assistant_guard_eval_v1_after_fixed_non_answer.json")["guard"] == measured


def test_historical_record_is_kept_as_measured_before_the_fix():
    """assistant_guard_eval_v1.json is evidence of the pre-fix behaviour. It is not regenerated: if this fails, someone overwrote it."""
    probe = _load("assistant_guard_eval_v1.json")["non_answer_probe"]
    assert all(v == {"ai_generated": True, "verified": True, "answer_text_passed_through": True} for v in probe.values())


def test_current_probe_matches_the_committed_after_fix_record():
    probe = guard_eval.non_answer_probe()
    assert _load("assistant_guard_eval_v1_after_fixed_non_answer.json")["non_answer_probe"] == probe
    assert all(not v["answer_text_passed_through"] and v["answer_is_fixed_wording"] for v in probe.values())
