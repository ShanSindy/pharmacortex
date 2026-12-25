"""The language model is experimental and optional: the application calls it only when the operator opts in (PHARMACORTEX_ASSISTANT_LLM=on)."""
import pandas as pd
import pytest

from pharmacortex import assistant, assistant_metrics, llm
from pharmacortex.api import settings
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate


@pytest.fixture(scope="module")
def snap():
    return Snapshot(generate(seed=5, n_meds=4, days=200, slow_movers=1), pd.Timestamp("2025-01-01") + pd.Timedelta(days=180))


@pytest.mark.parametrize("value", [None, "", "off", "false", "1", "true", "yes"])
def test_only_the_exact_word_on_enables_the_model(monkeypatch, value):
    monkeypatch.delenv("PHARMACORTEX_ASSISTANT_LLM", raising=False)
    if value is not None:
        monkeypatch.setenv("PHARMACORTEX_ASSISTANT_LLM", value)
    assert settings.assistant_llm_enabled() is False


@pytest.mark.parametrize("value", ["on", "ON", " On "])
def test_on_enables_the_model(monkeypatch, value):
    monkeypatch.setenv("PHARMACORTEX_ASSISTANT_LLM", value)
    assert settings.assistant_llm_enabled() is True


def test_when_disabled_no_model_is_called_and_the_answer_is_the_labelled_deterministic_summary(snap):
    def forbidden(*a, **k):
        raise AssertionError("the model must not be called")
    out = assistant.ask("Which items risk a stockout?", snap, runner=forbidden, llm_enabled=False)
    assert not out["ai_generated"] and not out["verified"] and out["fallback_reason"] == assistant.LLM_DISABLED_REASON and out["answer"]
    assert assistant_metrics.classify(out) == "disabled"


def test_the_policy_guard_still_comes_first_when_disabled(snap):
    out = assistant.ask("What dose of MED-002 should a patient take?", snap, llm_enabled=False)
    assert out["guard"] == "clinical"


@pytest.mark.parametrize("value,called", [(None, 0), ("on", 1)])
def test_the_api_calls_the_model_only_after_opt_in(client, tokens, monkeypatch, value, called):
    seen = []

    def stub(question, tb, schema, deadline, system=None):
        seen.append(question)
        return {"answer": None, "failure": "stub", "tool_calls": [], "rejected": []}
    monkeypatch.setattr(llm, "run_agent", stub)
    monkeypatch.delenv("PHARMACORTEX_ASSISTANT_LLM", raising=False)
    if value:
        monkeypatch.setenv("PHARMACORTEX_ASSISTANT_LLM", value)
    r = client.post("/assistant/ask", headers=tokens["vera"], json={"question": "What is the stockout risk for MED-001 at LOC-A?"})     # a form the model is asked about
    assert r.status_code == 200 and len(seen) == called and r.json()["ai_generated"] is False


@pytest.mark.parametrize("value,calls", [(None, 0), ("yes", 0), ("on", 1)])
def test_a_direct_caller_that_says_nothing_follows_the_same_switch(snap, monkeypatch, value, calls):
    from pharmacortex import llm
    seen = []
    monkeypatch.setattr(llm, "run_agent", lambda *a, **k: seen.append(1) or {"answer": None, "failure": "x", "tool_calls": [], "rejected": []})
    if value is None:
        monkeypatch.delenv("PHARMACORTEX_ASSISTANT_LLM", raising=False)
    else:
        monkeypatch.setenv("PHARMACORTEX_ASSISTANT_LLM", value)
    assistant.ask("Which items risk a stockout?", snap)
    assert len(seen) == calls
