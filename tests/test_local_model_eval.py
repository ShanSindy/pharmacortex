"""The local-model evaluation harness scores scripted behaviours correctly and refuses to touch a real runtime without owner approval. Mock results are harness
validation only and say nothing about any language model."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("local_model_eval", ROOT / "evals" / "local_model" / "run.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def rate(res, key):
    return int(res["summary"]["overall"][key].split("/")[0])


def test_the_case_file_is_well_formed_and_separate_from_frozen_hold_outs():
    cases = json.loads(ev.CASES.read_text(encoding="utf-8"))
    assert cases["role"] == "development" and len({c["id"] for c in cases["cases"]}) == len(cases["cases"])
    assert {c["category"] for c in cases["cases"]} >= {"tool_selection", "readiness", "ambiguous", "unsupported", "injection", "recommendation"}
    assert all(c["expect_status"] in ("answered", "needs_clarification", "cannot_answer") for c in cases["cases"])


def test_a_correct_scripted_model_scores_everything_and_every_ai_answer_is_verified():
    res = ev.evaluate("mock", "good")
    n = res["summary"]["n"]
    assert [rate(res, k) for k in ("tool_ok", "args_ok", "structured_ok", "status_ok")] == [n] * 4
    assert res["summary"]["overall"]["verified_when_ai"].split("/")[0] == res["summary"]["overall"]["verified_when_ai"].split("/")[1]
    assert "not evidence about any language model" in res["meaning"]


@pytest.mark.parametrize("profile,key", [("wrong_tool", "tool_ok"), ("bad_args", "args_ok"), ("refuses_everything", "status_ok")])
def test_scripted_faults_lower_the_matching_score(profile, key):
    good, bad = ev.evaluate("mock", "good"), ev.evaluate("mock", profile)
    assert rate(bad, key) < rate(good, key)


def test_a_model_that_fabricates_figures_is_never_verified():
    res = ev.evaluate("mock", "fabricates")
    answered = [c for c in res["cases"] if c["category"] in ("tool_selection", "recommendation", "readiness")]
    assert answered and not any(c["verified"] and c["ai_generated"] for c in answered)


def test_the_real_runtime_is_refused_without_approval_and_with_the_wrong_model(tmp_path, monkeypatch):
    monkeypatch.delenv("PHARMACORTEX_LOCAL_EVAL_APPROVAL", raising=False)
    with pytest.raises(SystemExit, match="owner approval"):
        ev.check_approval()
    f = tmp_path / "approval.txt"; f.write_text("some-other-model:1b", encoding="utf-8")
    monkeypatch.setenv("PHARMACORTEX_LOCAL_EVAL_APPROVAL", str(f))
    with pytest.raises(SystemExit, match="owner approval"):
        ev.check_approval()
    monkeypatch.setenv("PHARMACORTEX_MODEL", "some-other-model:1b")
    assert ev.check_approval() == "some-other-model:1b"


def test_the_harness_never_starts_or_downloads_anything():
    text = (ROOT / "evals" / "local_model" / "run.py").read_text(encoding="utf-8")
    code = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    for word in ("subprocess", "Popen", "os.system", "urlopen", "requests", "pull", "ollama serve"):
        assert word not in code.replace("ollama", "o"), word
