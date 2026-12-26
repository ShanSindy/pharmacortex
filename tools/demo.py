"""The synthetic demonstration in one command, in a database of its own.

    python tools/demo.py start          # create or reuse it, then serve on http://127.0.0.1:8012/ until Ctrl+C
    python tools/demo.py reset          # drop the demonstration database and its password file (stop the server first)

It only ever uses the database `pharmacortex_demo_scenario` in this checkout's local cluster, so the development and test databases are never seeded over. The accounts are
those of `python -m pharmacortex.cli demo`; their generated passwords are in .local/demo/ (git-ignored). Running `start` again keeps what was done in it. Build the
pages first (`npm run build` in frontend/). Not for deployments: it refuses a shell with mounted secrets."""
from __future__ import annotations

import argparse
import os
import secrets
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]      # this checkout's code, whatever the environment has installed

import dev_db  # noqa: E402

HOME = ROOT / ".local" / "demo"
DB, PORT = "pharmacortex_demo_scenario", 8012
REDIRECTS = ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE")       # libpq would follow these somewhere other than the address given


def decide(users: set[str], loaded: bool) -> str:
    """'load' an empty database, 'serve' one whose demonstration finished loading, refuse anything else."""
    from pharmacortex.demo import PEOPLE
    if not users:
        return "load"
    if set(PEOPLE) <= users and loaded:
        return "serve"
    raise SystemExit(f"{DB} has accounts but not a finished demonstration; run `python tools/demo.py reset` and start again")


def set_up(python: Callable[..., None]) -> None:
    """Load the demonstration into the configured database unless it is already there. One start at a time: seeding replaces the data."""
    from sqlalchemy import func, select, text

    from pharmacortex import demo
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    key = "hashtext('pharmacortex-demonstration')"
    with db.engine().connect() as lock:
        got = lock.execute(text(f"select pg_try_advisory_lock({key})")).scalar()
        lock.commit()
        if not got:
            raise SystemExit("another start is setting the demonstration up; wait for it, then run start again")
        try:
            with db.session() as s:
                users = set(demo._accounts(s))
                made = s.scalar(select(m.User.created_at).where(m.User.username == "demo_admin"))
                # the load writes this record last, so it is missing if the run was killed partway
                loaded = made is not None and bool(s.scalar(select(func.count()).select_from(m.AuditLog).where(
                    m.AuditLog.action == "demo.load", m.AuditLog.outcome == "ok", m.AuditLog.ts >= made)))
            passwords = HOME / demo.PASSWORD_FILE
            if decide(users, loaded) == "load":
                passwords.unlink(missing_ok=True)              # this tool's own file, and no account uses it
                python("pharmacortex.cli", "seed")             # this database only, and it has no account yet
                try:
                    demo.load(HOME)
                except demo.Refused as e:
                    raise SystemExit(str(e)) from None
            elif not passwords.is_file():
                raise SystemExit("the password file is gone; run `python tools/demo.py reset` and start again")
        finally:
            lock.execute(text(f"select pg_advisory_unlock({key})"))
            lock.commit()


def _start(port: int) -> int:
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit("the pages are not built: run `npm run build` in frontend/ first")
    dev_db.start()
    dev_db.ensure_database(DB)
    os.environ.update(PHARMACORTEX_DATABASE_URL=dev_db.uri(DB), PHARMACORTEX_MIGRATION_DATABASE_URL=dev_db.uri(DB, owner=True), PYTHONPATH=str(ROOT / "src"),
                      PHARMACORTEX_JWT_SECRET=secrets.token_urlsafe(32))       # a sign-in here is not accepted by another server of this checkout

    def python(*args: str) -> None:
        subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)

    python("alembic", "upgrade", "head")
    set_up(python)
    from pharmacortex import demo
    from pharmacortex.api import db
    db.engine().dispose()
    print(f"demonstration: http://127.0.0.1:{port}/  accounts and passwords: {HOME / demo.PASSWORD_FILE}  (Ctrl+C stops it)", flush=True)
    try:
        return subprocess.call([sys.executable, "-m", "uvicorn", "pharmacortex.server:app", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"], cwd=ROOT)
    except KeyboardInterrupt:
        return 0


def _reset() -> int:
    dev_db.start()
    try:
        dev_db.drop_database(DB)
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"could not drop {DB}; stop the demonstration server first. {(e.stderr or '').strip()}") from None
    (HOME / "demo_scenario_users.json").unlink(missing_ok=True)
    print(f"dropped {DB} and its password file")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("command", choices=("start", "reset"))
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args(argv)
    if os.environ.get("PHARMACORTEX_SECRETS_DIR"):
        raise SystemExit("secrets are mounted, as in a deployment; the demonstration is for local development only")
    if found := [name for name in REDIRECTS if os.environ.get(name)]:
        raise SystemExit(f"{', '.join(found)} is set, which could send the connection elsewhere; unset it first")
    with socket.socket() as probe:                                     # before anything is changed; for reset, a server still running
        if probe.connect_ex(("127.0.0.1", args.port)) == 0 and args.port:
            raise SystemExit(f"port {args.port} is in use; stop what is listening there (the demonstration server, if it is running) or give --port")
    return _start(args.port) if args.command == "start" else _reset()


if __name__ == "__main__":
    raise SystemExit(main())
