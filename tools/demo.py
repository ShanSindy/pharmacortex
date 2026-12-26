"""The synthetic demonstration in one command, in a database of its own.

    python tools/demo.py start          # create or reuse it, then serve on http://127.0.0.1:8012/ until Ctrl+C
    python tools/demo.py reset          # drop the demonstration database and its password file (stop the server first)

It only ever uses the database `pharmacortex_demo` in this checkout's local cluster, so the development and test databases are never seeded over. The accounts are
those of `python -m pharmacortex.cli demo`; their generated passwords are in .local/demo/ (git-ignored). Running `start` again keeps what was done in it. Build the
pages first (`npm run build` in frontend/). Not for deployments: it refuses a shell with mounted secrets."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import dev_db

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / ".local" / "demo"
DB, PORT = "pharmacortex_demo", 8012


def decide(users: set[str]) -> str:
    """'load' an empty database, 'serve' one that holds the demonstration, refuse anything else (an unfinished load included)."""
    from pharmacortex.demo import PEOPLE
    if not users:
        return "load"
    if set(PEOPLE) <= users:
        return "serve"
    raise SystemExit(f"{DB} has accounts but not the whole demonstration; run `python tools/demo.py reset` and start again")


def _start(port: int) -> int:
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit("the pages are not built: run `npm run build` in frontend/ first")
    dev_db.start()
    dev_db.ensure_database(DB)
    os.environ.update(PHARMACORTEX_DATABASE_URL=dev_db.uri(DB), PHARMACORTEX_MIGRATION_DATABASE_URL=dev_db.uri(DB, owner=True), PYTHONPATH=str(ROOT / "src"))

    def python(*args: str) -> None:
        subprocess.run([sys.executable, "-m", *args], cwd=ROOT, check=True)

    python("alembic", "upgrade", "head")
    from sqlalchemy import select

    from pharmacortex import demo
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        action = decide(set(s.scalars(select(m.User.username))))
    if action == "load":
        python("pharmacortex.cli", "seed")          # this database only, and it has no account yet
        try:
            demo.load(HOME)
        except demo.Refused as e:
            raise SystemExit(str(e)) from None
    db.engine().dispose()
    print(f"demonstration: http://127.0.0.1:{port}/  accounts and passwords: {HOME / demo.PASSWORD_FILE}  (Ctrl+C stops it)", flush=True)
    try:
        return subprocess.call([sys.executable, "-m", "uvicorn", "pharmacortex.server:app", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"], cwd=ROOT)
    except KeyboardInterrupt:
        return 0


def _reset() -> int:
    dev_db.start()
    dev_db.drop_database(DB)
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
    return _start(args.port) if args.command == "start" else _reset()


if __name__ == "__main__":
    raise SystemExit(main())
