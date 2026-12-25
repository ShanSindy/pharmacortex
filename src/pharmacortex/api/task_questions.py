"""Typed questions about recorded work. A short allowlist of whole-question forms; anything with one word more is not matched and goes to the ordinary assistant.
No model is involved. Reads go through the task and handoff listings, so membership, refusals and their audit entries are exactly those of the pages. Only task and
handoff numbers, types and counts are returned: no titles, notes or names."""
import re
from typing import Any

from sqlalchemy.orm import Session

from . import handoffs, settings, tasks
from . import models as m

_ASK = r"(?:(?:show(?: me)?|list|what are|which are|are there(?: any)?) )?(?:(?:the|any|our|my team's) )?"
_AT = r"(?: (?:at|for|in) (?P<loc>loc-[a-c]))?"
_FORMS = {
    "overdue": [_ASK + "overdue tasks" + _AT, "which tasks are overdue" + _AT],
    "unresolved": [_ASK + "(?:unresolved|unfinished|open) (?:issues|tasks)" + _AT, "which (?:issues|tasks) are (?:unresolved|unfinished)" + _AT],
    "restock": [_ASK + "restocking tasks (?:needing|that need) attention" + _AT, "which restocking tasks need attention" + _AT],
    "handoffs": [_ASK + "handoffs? (?:items )?(?:requiring|that require|that need|needing) follow-?up" + _AT,
                 "which handoffs? (?:items )?(?:require|need) follow-?up" + _AT],
}


def parse(question: str) -> tuple[str, str | None] | None:
    text = " ".join(question.lower().split()).rstrip(" ?.")
    for kind, forms in _FORMS.items():
        for form in forms:
            if found := re.fullmatch(form, text):
                return kind, found["loc"].upper() if found["loc"] else None
    return None


def _listed(rows: list[str]) -> str:
    return ", ".join(rows[:20]) + (f" and {len(rows) - 20} more" if len(rows) > 20 else "")


def _by_location(items: list[dict[str, Any]], label: str) -> list[str]:
    places = sorted({i["location_id"] for i in items})
    return [f"{place}: " + _listed([f"{label} {i['id']}" + (f" ({i['kind'].replace('_', ' ')})" if "kind" in i else "") for i in items if i["location_id"] == place])
            for place in places]


def answer(session: Session, user: m.User, kind: str, location: str | None) -> dict[str, Any]:
    scope = tasks.granted_locations(session, user)
    if not scope and location is None:
        return {"status": "cannot_answer", "answer": "You are not a member of any location's task team, so no recorded work is shown to you.", "sources": []}
    where = location or ", ".join(scope)
    if kind == "handoffs":
        found = handoffs.pending_or_all(session, user, location, True, 1, settings.MAX_PAGE_SIZE)
        items, total = found["items"], found["total"]
        head = f"{total} handoff{'' if total == 1 else 's'} not yet acknowledged at {where}." if total else f"No recorded handoff is waiting for acknowledgement at {where}."
        lines, sources = _by_location(items, "handoff"), [f"handoff:{i['id']}" for i in items]
    else:
        found = tasks.listing(session, user, location=location, state="unfinished", kind="restock" if kind == "restock" else None, priority=None,
                              mine=False, overdue=kind == "overdue", escalated=False, page=1, size=settings.MAX_PAGE_SIZE)
        items, total = found["items"], found["total"]
        waiting = [t for t in items if t["escalation"] and not t["escalation"]["acknowledged_at"]]
        if kind == "restock":
            items = [t for t in items if t["overdue"] or t in waiting or t["priority"] != "normal" or not t["owner"]]
            head = (f"{len(items)} restocking task{'' if len(items) == 1 else 's'} need attention at {where} (overdue, escalated, high or urgent, or without an owner), "
                    f"of {total} unfinished.") if items else f"No recorded restocking task needs attention at {where}; {total} unfinished."
        elif kind == "overdue":
            head = (f"{total} overdue task{'' if total == 1 else 's'} at {where}, by the server date {found['today']}." if total
                    else f"No recorded task is overdue at {where}, by the server date {found['today']}.")
        else:
            head = (f"{total} unfinished task{'' if total == 1 else 's'} at {where}, with {len(waiting)} escalation{'' if len(waiting) == 1 else 's'} waiting." if total
                    else f"No recorded task is unfinished at {where}.")
        if total > len(found["items"]):
            head += f" Only the first {len(found['items'])} were examined; open the Tasks page for the rest."
        lines, sources = _by_location(items, "task"), [f"task:{t['id']}" for t in items]
    note = "This covers recorded work only; it says nothing about stock or about work nobody wrote down."
    return {"status": "answered", "answer": "\n".join([head, *lines, note]), "sources": sources[:50]}
