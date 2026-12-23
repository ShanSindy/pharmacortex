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


# ---- guards required by the review: no accidental inference, development data only ------------------------------------------------------------------------
def test_a_mock_run_opens_no_network_connection(monkeypatch):
    import socket
    import urllib.request

    def boom(*a, **k):
        raise AssertionError("the mock runtime must not touch the network")
    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert ev.evaluate("mock", "good")["summary"]["n"] > 0


def test_the_real_runtime_is_refused_inside_evaluate_without_approval_and_makes_no_request(monkeypatch):
    import urllib.request

    def boom(*a, **k):
        raise AssertionError("no request may be made before the gates pass")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.delenv("PHARMACORTEX_LOCAL_EVAL_APPROVAL", raising=False)
    with pytest.raises(SystemExit, match="owner approval"):
        ev.evaluate("ollama", "good")


def test_a_non_loopback_runtime_url_is_refused_even_with_an_approval_file(tmp_path, monkeypatch):
    import urllib.request
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no request")))
    f = tmp_path / "approval.txt"; f.write_text("m:1b", encoding="utf-8")
    monkeypatch.setenv("PHARMACORTEX_MODEL", "m:1b"); monkeypatch.setenv("PHARMACORTEX_LOCAL_EVAL_APPROVAL", str(f))
    for url in ("http://203.0.113.5:11434", "https://api.example.com", "http://ollama.internal:11434"):
        monkeypatch.setenv("PHARMACORTEX_OLLAMA_URL", url)
        with pytest.raises(SystemExit, match="not loopback"):
            ev.evaluate("ollama", "good")
    monkeypatch.setenv("PHARMACORTEX_OLLAMA_URL", "http://127.0.0.1:11437")
    assert ev.check_loopback().startswith("http://127.0.0.1")


def test_only_development_case_files_are_accepted(tmp_path, monkeypatch):
    for role in ("frozen", "security", "sealed", None):
        f = tmp_path / f"cases_{role}.json"
        f.write_text(json.dumps({"version": 1, "role": role, "cases": []}), encoding="utf-8")
        monkeypatch.setattr(ev, "CASES", f)
        with pytest.raises(SystemExit, match="development cases only"):
            ev.load_cases()


# ---- version 2 development profile and runtime-failure behaviour (mock runtime: software correctness, not model quality) -------------------------------------------
def test_profile_v2_keeps_every_v1_case_unchanged_and_adds_readiness_variants():
    v1 = ev.load_cases("v1")
    v2 = ev.load_cases("v2")
    assert v2[:len(v1)] == v1 and len(v2) > len(v1)
    assert {c.get("readiness_fixture") for c in v2} >= {"no_evidence", "unsupported_version", "malformed", "none", "assessed_warning", "injected_text"}
    assert {c["category"] for c in v2} >= {"readiness_variants", "current_vs_historical", "unauthorized", "injection", "ambiguous", "unsupported"}


def test_profile_v2_is_scored_correctly_for_a_correct_scripted_model_and_a_faulty_one():
    good = ev.evaluate("mock", "good", "v2")
    n = good["summary"]["n"]
    assert [rate(good, k) for k in ("tool_ok", "args_ok", "structured_ok", "status_ok")] == [n] * 4 and good["cases_file"] == "cases_dev_v2.json"
    assert rate(ev.evaluate("mock", "wrong_tool", "v2"), "tool_ok") < n


@pytest.mark.parametrize("fixture,status", [("no_evidence", "no_evidence"), ("unsupported_version", "unsupported_version"), ("malformed", "malformed"), ("assessed_warning", "assessed")])
def test_each_stored_evidence_fixture_reaches_the_tool_as_its_own_state(fixture, status):
    from pharmacortex.tools import ToolBox
    tb = ToolBox(ev.make_snapshot(), readiness=ev.stored_evidence(fixture, "LOC-A", "MED-001"))
    assert tb.call("get_recommendation_readiness", {"location_id": "LOC-A", "med_id": "MED-001"})["readiness_status"] == status
    assert ToolBox(ev.make_snapshot(), readiness=ev.stored_evidence("none", "LOC-A", "MED-001")).call(
        "get_recommendation_readiness", {"location_id": "LOC-A", "med_id": "MED-001"})["found"] == "no"


@pytest.mark.parametrize("runner,reason", [
    (lambda q, tb, sch, d: {"answer": None, "failure": "timeout after 180 s", "tool_calls": [], "rejected": [], "latency_s": 180.0}, "model unavailable or failed"),
    (lambda q, tb, sch, d: {"answer": None, "failure": "connection refused", "tool_calls": [], "rejected": [], "latency_s": 0.0}, "model unavailable or failed"),
    (lambda q, tb, sch, d: (_ for _ in ()).throw(RuntimeError("boom")), "assistant error: RuntimeError"),
])
def test_runtime_failure_ends_in_the_labelled_deterministic_summary_never_a_guess(runner, reason):
    from pharmacortex import assistant
    out = assistant.ask("What is the stockout probability for MED-001 at LOC-A?", ev.make_snapshot(), runner=runner, readiness={})
    assert out["ai_generated"] is False and out["verified"] is False and out["fallback_reason"].startswith(reason) and out.get("answer")


def test_every_row_records_the_first_call_and_why_a_rejected_answer_was_rejected():
    res = ev.evaluate("mock", "fabricates")
    assert all("first_call" in r and "verifier_problems" in r for r in res["cases"])
    rejected = [r for r in res["cases"] if r["fallback_reason"] == "answer failed verification"]
    assert rejected and all(r["verifier_problems"] and r["first_call"] for r in rejected)
    good = ev.evaluate("mock", "good")["cases"]
    assert all(r["verifier_problems"] == [] for r in good if r["verified"])


def test_the_real_runtime_evaluation_uses_the_applications_own_repair_round(monkeypatch):
    seen = {}
    import pharmacortex.llm as llm
    monkeypatch.setattr(llm, "repair_answer", lambda q, tb, prev, problems, schema, system=None, timeout=0: seen.update(system=system, problems=problems) or {"status": "cannot_answer", "answer": "x", "claims": []})
    fixed = ev.real_repairer()("q", None, {"status": "answered", "answer": "a", "claims": []}, [{"reason": "r"}], {"type": "object"})
    assert fixed["status"] == "cannot_answer" and seen["system"] == ev.assistant.ASSISTANT_SYSTEM and seen["problems"] == [{"reason": "r"}]
