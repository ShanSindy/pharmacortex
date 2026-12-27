"""Typed questions about recorded work: a short list of exact forms, answered without a model, under the same membership as the task and handoff pages."""
import pytest

import test_tasks
from test_tasks import act, make, ok

world = test_tasks.world


def ask(client, world, question, who="vera", **over):
    return client.post("/assistant/ask", headers=world[who], json={"question": question} | over)


def answer(client, world, question, who="vera", **over):
    out = ok(ask(client, world, question, who, **over))
    assert out["ai_generated"] is False and out["claims"] == []
    return out


@pytest.fixture()
def work(client, world):
    from sqlalchemy import text

    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from handoffs"))      # other tests leave theirs behind
        s.commit()
    late = ok(make(client, world, title="PRIVATE-TITLE late", due_date="2001-01-01", kind="other"))
    restock = ok(make(client, world, title="PRIVATE-TITLE restock", priority="urgent"))
    quiet = ok(make(client, world, title="quiet restock", kind="restock"))
    ok(act(client, world, quiet, "claim"))                                # owned, normal priority, not late: needs no attention
    ok(act(client, world, late, "escalate", note="PRIVATE-NOTE"))
    elsewhere = ok(make(client, world, "ana", location_id="LOC-B", due_date="2001-01-01"))
    assert client.post("/handoffs", headers=world["vera"], json={"request_id": "handoff-questions-1", "location_id": "LOC-A"}).status_code == 200
    return {"late": late["id"], "restock": restock["id"], "quiet": quiet["id"], "elsewhere": elsewhere["id"]}


@pytest.mark.parametrize("question", ["overdue tasks", "Show overdue tasks?", "Which tasks are overdue?", "what are the overdue tasks at LOC-A"])
def test_overdue_tasks_of_the_readers_locations_only(client, world, work, question):
    out = answer(client, world, question)
    assert out["status"] == "answered" and f"task {work['late']}" in out["answer"]
    assert f"task:{work['elsewhere']}" not in out["sources"] and "LOC-B" not in out["answer"]
    assert "PRIVATE" not in str(out)


def test_restocking_tasks_needing_attention_leaves_out_the_ones_in_hand(client, world, work):
    said = answer(client, world, "Which restocking tasks need attention?")["answer"]
    assert f"task {work['restock']}" in said and f"task {work['quiet']}" not in said


def test_unresolved_issues_count_waiting_escalations(client, world, work):
    said = answer(client, world, "What are the unresolved issues at LOC-A?")["answer"]
    assert "3 unfinished" in said and "1 escalation waiting" in said


def test_handoffs_requiring_follow_up(client, world, work):
    said = answer(client, world, "Which handoffs require follow-up?", "otto")["answer"]
    assert "1 handoff not yet acknowledged" in said


def test_another_location_is_refused_and_a_person_in_no_team_is_told_so(client, world, work):
    assert ask(client, world, "overdue tasks at LOC-B").status_code == 403
    assert ask(client, world, "overdue tasks", location="LOC-B").status_code == 403
    from sqlalchemy import text

    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from task_grants where user_id = (select id from users where username = 'vera')"))
        s.commit()
    out = answer(client, world, "overdue tasks")
    assert out["status"] == "cannot_answer" and "not a member" in out["answer"] and str(work["late"]) not in out["answer"]


def test_an_empty_answer_is_not_an_all_clear(client, world):
    said = answer(client, world, "overdue tasks at LOC-A")["answer"]
    assert "No recorded" in said and "recorded work only" in said


def test_two_different_locations_are_not_silently_reduced_to_one(client, world, work):
    assert answer(client, world, "overdue tasks at LOC-A", location="LOC-B")["status"] == "needs_clarification"


@pytest.mark.parametrize("question", [
    "overdue tasks and cancel them", "complete the overdue tasks", "overdue tasks for patient John", "show me overdue tasks notes",
    "which tasks are overdue and what dose should I give?"])
def test_anything_beyond_the_exact_forms_is_not_answered_from_the_tasks(client, world, work, question):
    out = ok(ask(client, world, question))
    assert f"task {work['late']}" not in out["answer"] and "PRIVATE" not in str(out)


def test_the_question_is_audited(client, world, work):
    answer(client, world, "overdue tasks")
    entry = client.get("/audit", headers=world["adam"], params={"action": "assistant.ask", "limit": 1}).json()["items"][0]
    assert entry["username"] == "vera" and entry["detail"]["tools"] == ["recorded_work"]


def test_what_was_not_examined_is_never_denied(client, world, work, monkeypatch):
    from pharmacortex.api import settings
    ok(act(client, world, ok(client.get(f"/tasks/{work['restock']}", headers=world["vera"])), "claim"))
    ok(act(client, world, ok(client.get(f"/tasks/{work['restock']}", headers=world["vera"])), "update", priority="normal"))
    monkeypatch.setattr(settings, "MAX_PAGE_SIZE", 1)
    restock = answer(client, world, "Which restocking tasks need attention?")["answer"]
    assert "No recorded restocking task needs attention" not in restock and "among the first 1 of 2" in restock
    assert "1 escalation waiting" in answer(client, world, "unresolved issues at LOC-A")["answer"]
    assert client.post("/handoffs", headers=world["otto"], json={"request_id": "handoff-questions-2", "location_id": "LOC-A"}).status_code == 200
    handoffs = answer(client, world, "Which handoffs require follow-up?")["answer"]
    assert "2 handoffs" in handoffs and "Only the first 1" in handoffs


def test_handoff_questions_keep_to_the_readers_locations(client, world, work):
    assert client.post("/handoffs", headers=world["ana"], json={"request_id": "handoff-questions-3", "location_id": "LOC-B"}).status_code == 200
    out = answer(client, world, "Which handoffs require follow-up?")
    assert "LOC-B" not in out["answer"] and "1 handoff not yet" in out["answer"]
    assert ask(client, world, "Which handoffs require follow-up at LOC-B?").status_code == 403


@pytest.mark.parametrize("question", ["discrepancies with outstanding follow-ups", "Which discrepancies have outstanding follow-ups?", "open discrepancy tasks at LOC-A"])
def test_discrepancy_follow_ups_are_tasks_not_findings(client, world, work, question):
    found = ok(make(client, world, title="PRIVATE-TITLE count", kind="inventory_discrepancy"))
    out = answer(client, world, question)
    assert out["status"] == "answered" and out["sources"] == [f"task:{found['id']}"]
    assert "follow-up task" in out["answer"] and "does not count a discrepancy nobody raised a task for" in out["answer"]
    assert "PRIVATE" not in str(out)


def test_overdue_assigned_tasks_leave_out_the_ones_nobody_has(client, world, work):
    taken = ok(make(client, world, title="late and taken", due_date="2001-01-01"))
    ok(act(client, world, taken, "claim"))
    out = answer(client, world, "which assigned tasks are overdue")
    assert out["sources"] == [f"task:{taken['id']}"] and "1 overdue task with an owner" in out["answer"]


def test_missing_information_names_what_is_missing(client, world, work):
    complete = ok(make(client, world, title="has both", due_date="2030-01-01"))
    ok(act(client, world, complete, "claim"))
    out = answer(client, world, "tasks missing an owner or a due date")
    assert f"task:{complete['id']}" not in out["sources"] and f"task:{work['quiet']}" in out["sources"]      # owned, but no due date
    assert "no owner or no due date" in out["answer"]


def test_what_changed_since_the_last_handoff(client, world, work):
    ok(act(client, world, ok(client.get(f"/tasks/{work['restock']}", headers=world["vera"])), "claim"))
    added = ok(make(client, world, title="PRIVATE-TITLE added"))
    out = answer(client, world, "what changed since the last handoff at LOC-A")
    assert out["status"] == "answered" and f"task:{added['id']}" in out["sources"] and f"task:{work['restock']}" in out["sources"]
    assert "1 raised since" in out["answer"] and "1 of them changed or reopened" in out["answer"]
    assert "Stock is not compared" in out["answer"] and "PRIVATE" not in str(out)


def test_without_a_handoff_there_is_nothing_to_compare_with(client, world, work):
    out = answer(client, world, "what changed since the last handoff at LOC-B", who="ana")
    assert out["status"] == "cannot_answer" and "nothing to compare with" in out["answer"] and out["sources"] == []


def test_what_changed_needs_one_location_the_reader_belongs_to(client, world, work):
    assert answer(client, world, "what changed since the last handoff", who="adam")["status"] == "needs_clarification"
    assert answer(client, world, "what changed since the last handoff")["status"] == "answered"      # vera belongs to one location only
    assert ask(client, world, "what changed since the last handoff at LOC-B").status_code == 403


@pytest.mark.parametrize("question", ["what changed", "what changed since my last shift", "what information is incomplete"])
def test_questions_with_no_single_meaning_are_not_guessed_at(client, world, work, question):
    assert f"task {work['late']}" not in ok(ask(client, world, question))["answer"]


def test_the_handoff_time_is_given_in_utc_whatever_zone_the_database_answers_in(client, world, work, monkeypatch):
    from pharmacortex.api import handoffs
    real = handoffs.since_latest

    def elsewhere(*args):
        found = real(*args)
        found["handoff"]["created_at"] = "2026-01-15T12:00:00-06:00"
        return found

    monkeypatch.setattr(handoffs, "since_latest", elsewhere)
    assert "written 2026-01-15 18:00 UTC" in answer(client, world, "what changed since the last handoff")["answer"]


def test_the_change_summary_says_what_its_counts_include(client, world, work, monkeypatch):
    from pharmacortex.api import handoffs
    monkeypatch.setattr(handoffs, "MAX_ITEMS", 1)
    ok(client.post("/handoffs", headers=world["vera"], json={"request_id": "handoff-questions-2", "location_id": "LOC-A"}))
    out = answer(client, world, "what changed since the last handoff")["answer"]
    assert "raised since and still unfinished" in out and "changed or reopened" in out
    assert "2 unfinished tasks did not fit in that handoff" in out


def test_each_task_with_something_missing_says_what(client, world, work):
    out = answer(client, world, "tasks missing an owner or a due date")["answer"]
    assert f"task {work['quiet']} (restock, no due date)" in out
    assert f"task {work['restock']} (" in out and "no owner, no due date" in out


def test_an_unknown_location_is_not_found_rather_than_refused(client, world):
    from fastapi import HTTPException
    from sqlalchemy import select

    from pharmacortex.api import db, handoffs
    from pharmacortex.api import models as m
    with db.session() as session, pytest.raises(HTTPException) as refused:
        handoffs.since_latest(session, session.scalar(select(m.User).where(m.User.username == "adam")), "LOC-Z")
    assert refused.value.status_code == 404
