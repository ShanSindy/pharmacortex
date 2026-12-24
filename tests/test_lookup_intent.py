"""Offline contract for a model that only pre-fills the guided lookup form. No model is called; the replies are written by hand."""
import json
import re
from pathlib import Path

import pytest

from pharmacortex.lookup_intent import Reading, Rejected, accept

KNOWN = {"location_id": {"LOC-A", "LOC-B"}, "med_id": {"MED-001", "MED-002"}, "supplier_id": {"SUP-01"}}
QUESTION = "What may expire for MED-001 at LOC-A?"


def reply(category="expiry", location_id="LOC-A", med_id="MED-001", supplier_id=None, **extra):
    return json.dumps({"category": category, "location_id": location_id, "med_id": med_id, "supplier_id": supplier_id, **extra})


def test_a_reading_that_matches_the_question_is_accepted():
    assert accept(QUESTION, reply(), KNOWN) == Reading("expiry", "LOC-A", "MED-001", None)


def test_the_selected_location_may_be_used_when_none_is_named():
    assert accept("what may expire?", reply(med_id=None), KNOWN, selected_location="LOC-A").location_id == "LOC-A"


@pytest.mark.parametrize("bad", [
    "not json", "[]", "{}", reply(category="unsupported"), reply(category="order_stock"), reply(category=["expiry"]), reply(answer="12 units"),
    reply(med_id="MED-123"), reply(med_id="MED-002"), reply(med_id=None), reply(location_id=None), reply(location_id="LOC-B"), reply(supplier_id="SUP-01"),
    reply(med_id=1), '{"category":"expiry","category":"stockout","location_id":"LOC-A","med_id":"MED-001","supplier_id":null}', reply() + " " * 500,
])
def test_anything_else_is_rejected(bad):
    with pytest.raises(Rejected):
        accept(QUESTION, bad, KNOWN, selected_location="LOC-B")


@pytest.mark.parametrize("question", ["what expires at LOC-A except MED-001?", "which items aren't expiring at LOC-A for MED-001?",
                                      "compare MED-001 and MED-002 at LOC-A", "x" * 501 + " MED-001 LOC-A", "expiry for MED-001 at LOC-A\u00bf"])
def test_questions_the_form_cannot_express_are_rejected(question):
    with pytest.raises(Rejected):
        accept(question, reply(), KNOWN)


def test_an_id_outside_what_the_user_may_see_is_rejected():
    with pytest.raises(Rejected):
        accept(QUESTION, reply(), {**KNOWN, "location_id": {"LOC-B"}})


def test_nothing_in_the_application_uses_it():
    src = Path(__file__).parents[1] / "src" / "pharmacortex"
    users = [p.name for p in src.rglob("*.py") if p.name != "lookup_intent.py" and re.search(r"\blookup_intent\b", p.read_text(encoding="utf-8"))]
    assert users == []
