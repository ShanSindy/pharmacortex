"""Contract for an OPTIONAL model that would only pre-fill the guided lookup form (docs/assistant-intent-only-proposal.md).

Nothing in the application imports this module: it calls no model and answers no question. It decides whether a model's proposed reading of a question may be
put into the form, for the user to check and submit. The rules are deliberately strict: a rejected reading costs the user a form to fill in; a wrong one that
looks right can mislead. It cannot tell whether the category itself was read correctly, which is why the user must still press the button."""
from __future__ import annotations

import json
import re
from collections.abc import Collection
from dataclasses import dataclass

# The guided lookup categories (#109). Once that module is on main, take them from it instead.
CATEGORIES = frozenset({"inventory", "stockout", "expiry", "waste", "purchase_orders", "supplier", "forecast", "readiness", "recommendations",
                        "review_history", "completeness"})
KEYS = frozenset({"category", "location_id", "med_id", "supplier_id"})
MAX_QUESTION, MAX_REPLY = 500, 500
_ID = {"location_id": r"LOC-[A-Z0-9]+", "med_id": r"MED-\d+", "supplier_id": r"SUP-\d+"}
_NEGATION = re.compile(r"\b(not|no|never|except|exclud\w*|without|other than|besides)\b|n't\b", re.I)


@dataclass(frozen=True)
class Reading:
    category: str
    location_id: str | None
    med_id: str | None
    supplier_id: str | None


class Rejected(ValueError):
    """The reading may not be used; the form is left for the user to fill in."""


def _unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
    if len(dict(pairs)) != len(pairs):
        raise Rejected("a key is repeated")
    return dict(pairs)


def accept(question: str, reply: str, known: dict[str, Collection[str]], selected_location: str | None = None) -> Reading:
    """The reading to put in the form, or Rejected. `known` maps each id key to the ids this user may see."""
    if len(question) > MAX_QUESTION or not question.isascii():
        raise Rejected("the question is too long or not plain text")
    if _NEGATION.search(question):
        raise Rejected("the form cannot express an exclusion")
    if len(reply) > MAX_REPLY:
        raise Rejected("the reply is too long")
    try:
        data = json.loads(reply, object_pairs_hook=_unique)
    except (json.JSONDecodeError, RecursionError):
        raise Rejected("the reply is not JSON") from None
    if not isinstance(data, dict) or set(data) != KEYS:
        raise Rejected("the reply must have exactly the four keys")
    if not isinstance(data["category"], str) or data["category"] not in CATEGORIES:
        raise Rejected("unsupported category")
    ids: dict[str, str | None] = {}
    for key, pattern in _ID.items():
        value = data[key]
        named = {x.upper() for x in re.findall(rf"(?<![\w-]){pattern}(?![\w-])", question, re.I)}
        if len(named) > 1:
            raise Rejected(f"the question names more than one {key}")
        if value is not None and (not isinstance(value, str) or value not in known.get(key, ())):
            raise Rejected(f"{key} is not a known id")
        if named:
            if value not in named:           # dropping or swapping a named item would answer a broader or different question
                raise Rejected(f"{key} does not match the question")
        elif value is not None and not (key == "location_id" and value == selected_location):
            raise Rejected(f"{key} was not named in the question")
        ids[key] = value
    return Reading(data["category"], **ids)
