"""Supported questions answered from the data with no model, through the same checks as a model's claims."""
import pandas as pd
import pytest

from pharmacortex import assistant, intent
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate
from test_intent import SUPPORTED


@pytest.fixture(scope="module")
def snap():
    return Snapshot(generate(seed=5, n_meds=6, days=300, slow_movers=1), pd.Timestamp("2025-01-01") + pd.Timedelta(days=250))


def never(*args):
    raise AssertionError("the model must not be called")


def off(snap, question, **kw):
    return assistant.ask(question, snap, runner=never, llm_enabled=False, structured=True, **kw)


@pytest.mark.parametrize("question", [q for q in SUPPORTED if "SUP-01" not in q])
def test_every_supported_form_is_answered_with_the_model_off(snap, question):
    out = off(snap, question)
    assert not out["ai_generated"] and out["claims"] and out["sources"] and out["answer"] and out["fallback_reason"] == assistant.LLM_DISABLED_REASON
    assert intent.check(intent.parse(question), out["claims"], _replay(snap, out)) == [] if intent.parse(question).kind != "ranking" else out["answer"].startswith("The ")


def _replay(snap, out):
    from pharmacortex.tools import ToolBox
    box = ToolBox(snap)
    for name, args in out["tool_calls"]:
        box.call(name, args)
    return box


def test_the_figures_are_the_ones_in_the_data(snap):
    inv = snap.ds.inventory
    on_hand = int(inv[(inv.date == snap.as_of) & (inv.location_id == "LOC-A") & (inv.med_id == "MED-001")].on_hand.iloc[0])
    out = off(snap, "How much MED-001 is on hand at LOC-A?")
    assert out["claims"][0]["value"] == on_hand and f": {on_hand} units" in out["answer"]


def test_a_figure_the_evidence_cannot_support_is_withheld_with_the_reason(snap):
    lots = snap.ds.lots[~((snap.ds.lots.location_id == "LOC-A") & (snap.ds.lots.med_id == "MED-001"))]
    gap = Snapshot(type(snap.ds)(**{**vars(snap.ds), "lots": lots}), snap.as_of)
    out = off(gap, "What is the expiry risk for MED-001 at LOC-A?")
    assert out["status"] == "cannot_answer" and "no lot records" in out["answer"] and out["claims"] == []


def test_an_unknown_item_is_reported_not_swapped(snap):
    out = off(snap, "How much MED-999 is on hand at LOC-A?")
    assert out["status"] == "cannot_answer" and "not in the current data" in out["answer"] and out["claims"] == []


def test_when_the_model_fails_the_same_direct_answer_is_the_fallback(snap):
    run = lambda *a: {"answer": None, "failure": "down", "tool_calls": [], "rejected": [], "latency_s": 0.01}      # noqa: E731
    out = assistant.ask("How much MED-001 is on hand at LOC-A?", snap, runner=run, structured=True)
    assert not out["ai_generated"] and out["claims"][0]["metric"] == "on_hand" and out["fallback_reason"] == "model unavailable or failed: down"


def test_the_guard_still_comes_first_and_unsupported_questions_get_no_figures(snap):
    assert off(snap, "What dose of MED-001 should a patient take?")["guard"] == "clinical"
    out = off(snap, "Why is MED-001 running out at LOC-A?")
    assert out["claims"] == [] and out["answer"] == assistant.NO_MODEL_TEXT
