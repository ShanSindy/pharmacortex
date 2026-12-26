"""A synthetic pharmacy operation to look around in: four accounts, their location teams and some work in each state (`python -m pharmacortex.cli demo`).

For demonstration on a local, seeded database only. It refuses a database that already has any task, handoff, team membership or demo account, so it cannot be
mixed into recorded work. Passwords are generated for each account and written to a git-ignored file, never printed. Tasks and the handoff are created through
the same services as the pages, so membership checks, history and audit are the ordinary ones. All text is invented and nonclinical."""
from __future__ import annotations

import datetime as dt
import json
import os
import secrets
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from .api import audit, db, handoffs, security, tasks
from .api import models as m

PASSWORD_FILE = "demo_scenario_users.json"
# account -> (application role, {location: supervisor})
PEOPLE: dict[str, tuple[str, dict[str, bool]]] = {
    "demo_technician": ("viewer", {"LOC-A": False}),
    "demo_supervisor": ("viewer", {"LOC-A": True}),
    "demo_coordinator": ("analyst", {"LOC-A": False, "LOC-B": False}),
    "demo_admin": ("admin", {}),
}


class Refused(Exception):
    pass


def _check(session: Any) -> list[str]:
    for model, what in ((m.Task, "tasks"), (m.Handoff, "handoffs"), (m.TaskGrant, "team memberships")):
        if session.scalar(select(func.count()).select_from(model)):
            raise Refused(f"this database already has {what}; the demonstration is only for a database without recorded work")
    if session.scalar(select(func.count()).select_from(m.User).where(m.User.username.in_(PEOPLE))):
        raise Refused("a demo account already exists; it will not be changed")
    meds = list(session.scalars(select(m.Medication.med_id).order_by(m.Medication.med_id).limit(6)))
    if len(meds) < 6 or any(session.get(m.Location, loc) is None for loc in ("LOC-A", "LOC-B")):
        raise Refused("seed the synthetic data first (python -m pharmacortex.cli seed)")
    return meds


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def load(secrets_dir: Path) -> dict[str, Any]:
    if os.environ.get("PHARMACORTEX_SECRETS_DIR"):
        raise Refused("secrets are mounted, as in a deployment; the demonstration is for local development only")
    passwords = {name: secrets.token_urlsafe(18) for name in PEOPLE}
    target = secrets_dir / PASSWORD_FILE
    with db.session() as s:
        meds = _check(s)
        _write_private(target, json.dumps(passwords, indent=1) + "\n")      # before the accounts exist, so there is never an account nobody can use
        for name, (role, teams) in PEOPLE.items():
            user = m.User(username=name, password_hash=security.hash_password(passwords[name]), role=role)
            s.add(user)
            s.flush()
            for location, supervisor in teams.items():
                s.add(m.TaskGrant(user_id=user.id, location_id=location, supervisor=supervisor))
                audit.add(s, None, "task.grant", entity="user", entity_id=name, location=location, supervisor="yes" if supervisor else "no")
        s.commit()
    made = _work(meds)
    return {"passwords": target, "tasks": made}


def _work(meds: list[str]) -> int:
    today = tasks.today()
    n = 0
    with db.session() as s:
        who = {u.username.removeprefix("demo_"): u for u in s.scalars(select(m.User).where(m.User.username.in_(PEOPLE)))}

        def new(person: str, kind: tasks.Kind, title: str, location: str = "LOC-A", **over: Any) -> dict[str, Any]:
            nonlocal n
            n += 1
            return tasks.create(s, who[person], tasks.NewTask(request_id=f"demo-scenario-{n:04d}", location_id=location, kind=kind, title=title, **over))

        def act(person: str, task: dict[str, Any], action: tasks.Action, **over: Any) -> dict[str, Any]:
            return tasks.change(s, who[person], task["id"], tasks.Change(action=action, version=task["version"], **over))

        count_bin = new("supervisor", "inventory_discrepancy", f"Recount the bin for {meds[0]}", med_id=meds[0], priority="high")
        expiry = new("technician", "expiry_review", f"Check short-dated stock of {meds[1]}", med_id=meds[1])
        late = new("coordinator", "supplier_followup", f"Ask the supplier about the late delivery of {meds[2]}", med_id=meds[2], due_date=today - dt.timedelta(days=2))
        act("technician", new("supervisor", "equipment", "Label printer at the receiving bench jams"), "escalate", note="Blocks receiving; needs someone to look today")
        act("technician", count_bin, "claim")
        handoffs.create(s, who["technician"], handoffs.NewHandoff(request_id="demo-scenario-handoff", location_id="LOC-A", note="Printer still jamming; supplier call outstanding."))
        # after the handoff, so that the next shift has something to compare
        expiry = act("technician", expiry, "claim")
        act("technician", expiry, "complete", note="Short-dated units moved to the front")
        act("coordinator", late, "comment", note="Left a message with the supplier")
        new("coordinator", "restock", f"Restock {meds[3]} at the dispensing shelf", med_id=meds[3], priority="urgent", due_date=today + dt.timedelta(days=1))
        new("coordinator", "restock", f"Restock {meds[4]}", location="LOC-B", med_id=meds[4])
    return n
