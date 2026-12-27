"""A synthetic pharmacy operation to look around in: four accounts, their location teams and some work in each state (`python -m pharmacortex.cli demo`).

For demonstration on a freshly seeded database on this machine only: it refuses one that has any account or recorded work, or that is somewhere else, so it cannot
add an administrator to a system in use. Passwords are generated for each account and written to a new git-ignored file, never printed. Tasks and the handoff are
created through the same services as the pages, so membership checks, history and audit are the ordinary ones. All text is invented and nonclinical."""
from __future__ import annotations

import datetime as dt
import json
import os
import secrets
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.engine import URL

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


def _accounts(session: Any) -> list[str]:
    return list(session.scalars(select(m.User.username)))


def _is_local(url: URL) -> bool:
    """The address itself must name this machine: a missing host or a host given as a parameter could be anywhere. (A tunnel cannot be told apart.)"""
    return url.host in ("127.0.0.1", "localhost", "::1") and not {"host", "hostaddr", "service"} & set(url.query)


def _check(session: Any) -> list[str]:
    if os.environ.get("PHARMACORTEX_SECRETS_DIR"):
        raise Refused("secrets are mounted, as in a deployment; the demonstration is for local development only")
    if os.environ.get("PGHOSTADDR") or os.environ.get("PGSERVICE") or not _is_local(db.engine().url):
        raise Refused("the database is not on this machine; the demonstration is for local development only")
    if _accounts(session):
        raise Refused("this database already has an account; the demonstration is only for a freshly seeded database")
    for model, what in ((m.Task, "tasks"), (m.Handoff, "handoffs"), (m.TaskGrant, "team memberships")):
        if session.scalar(select(func.count()).select_from(model)):
            raise Refused(f"this database already has {what}; the demonstration is only for a database without recorded work")
    meds = list(session.scalars(select(m.Medication.med_id).order_by(m.Medication.med_id).limit(6)))
    if len(meds) < 6 or any(session.get(m.Location, loc) is None for loc in ("LOC-A", "LOC-B")):
        raise Refused("seed the synthetic data first (python -m pharmacortex.cli seed)")
    return meds


def _claim_password_file(path: Path, text: str) -> None:
    """A new file only: passwords written for another database, or by a run still going, are never replaced."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        path.parent.chmod(0o700)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise Refused(f"{path} already exists, from an earlier demonstration; move or delete it first") from None
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def _remove(accounts: list[int]) -> None:
    """Take out what an unfinished run made. The database had no account or work before it, and only these accounts are touched."""
    with db.session() as s:
        s.execute(delete(m.Handoff).where(m.Handoff.created_by.in_(accounts)))
        s.execute(delete(m.Task).where(m.Task.created_by.in_(accounts)))
        s.execute(delete(m.TaskGrant).where(m.TaskGrant.user_id.in_(accounts)))
        s.execute(delete(m.User).where(m.User.id.in_(accounts)))
        audit.add(s, None, "demo.load", outcome="error", removed=len(accounts))
        s.commit()


def load(secrets_dir: Path) -> dict[str, Any]:
    passwords = {name: secrets.token_urlsafe(18) for name in PEOPLE}
    target = secrets_dir / PASSWORD_FILE
    accounts: list[int] = []
    with db.session() as s:
        meds = _check(s)
        _claim_password_file(target, json.dumps(passwords, indent=1) + "\n")      # before the accounts exist, so there is never an account nobody can use
    try:
        with db.session() as s:
            for name, (role, teams) in PEOPLE.items():
                user = m.User(username=name, password_hash=security.hash_password(passwords[name]), role=role)
                s.add(user)
                s.flush()
                accounts.append(user.id)
                for location, supervisor in teams.items():
                    s.add(m.TaskGrant(user_id=user.id, location_id=location, supervisor=supervisor))
                    audit.add(s, None, "task.grant", entity="user", entity_id=name, location=location, supervisor="yes" if supervisor else "no")
            s.commit()
        made = _work(meds)
        audit.record(None, "demo.load", accounts=len(accounts), tasks=made)
    except BaseException:          # an interrupt too: half a demonstration could not be run again
        _remove(accounts)
        target.unlink(missing_ok=True)      # only once the accounts are gone: while they may exist, this is their only password
        raise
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
