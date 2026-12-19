"""Provision the PharmaCortex database roles in one database: the schema owner (`pharmacortex_owner`, migrations only) and
the runtime role (`pharmacortex_app`, owns nothing). Runs the same deploy/initdb/roles.psql that Compose uses, through the
psql bundled with the pinned pixeltable-pgserver wheel. Idempotent; also hands over objects a pre-split database gave the
runtime role.

Usage (CI or any external server; the admin password comes from PGPASSWORD, role passwords from the environment):
  PGPASSWORD=... PHARMACORTEX_OWNER_PASSWORD=... PHARMACORTEX_APP_PASSWORD=... \\
  python tools/db_roles.py --host 127.0.0.1 --port 5432 --admin-user postgres --db pharmacortex_test"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SQL = ROOT / "deploy" / "initdb" / "roles.psql"
OWNER, APP = "pharmacortex_owner", "pharmacortex_app"


def psql_path(platform: str = sys.platform) -> Path:
    import pixeltable_pgserver
    return Path(pixeltable_pgserver.__file__).parent / "pginstall" / "bin" / ("psql.exe" if platform == "win32" else "psql")


def valid_name(name: str) -> str:
    if not name or not name.replace("_", "").isalnum():
        raise SystemExit(f"invalid database name {name!r}")
    return name


def provision(host: str, port: int, admin_user: str, db: str, owner_pw: str, app_pw: str, env: dict) -> None:
    """`env` carries the admin's PGPASSWORD and what the platform needs to start a process (see dev_db.pg_env). The role
    passwords travel in the child's environment, never on its command line."""
    if not owner_pw or not app_pw:
        raise SystemExit("role passwords must not be empty")
    cmd = [str(psql_path()), "-h", host, "-p", str(port), "-U", admin_user, "-d", valid_name(db), "-q", "-X",
           "-v", "ON_ERROR_STOP=1", "-v", f"db={db}", "-f", str(SQL)]
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=0x08000000 if sys.platform == "win32" else 0,   # CREATE_NO_WINDOW
                       env={**env, "PHARMACORTEX_OWNER_PASSWORD": owner_pw, "PHARMACORTEX_APP_PASSWORD": app_pw})
    if r.returncode:
        # psql may echo the failing statement ("LINE 1: alter role ... password '...'"); never pass that on to logs.
        safe = [ln for ln in r.stderr.splitlines() if "password" not in ln.lower() and not ln.lstrip().startswith(("LINE", "^"))]
        raise SystemExit(f"role provisioning failed for {db!r}: {' '.join(safe).strip() or 'see the server log'}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=5432)
    p.add_argument("--admin-user", required=True)
    p.add_argument("--db", required=True)
    a = p.parse_args(argv)
    try:
        owner_pw, app_pw = os.environ["PHARMACORTEX_OWNER_PASSWORD"], os.environ["PHARMACORTEX_APP_PASSWORD"]
    except KeyError as e:
        raise SystemExit(f"{e.args[0]} is not set") from None
    provision(a.host, a.port, a.admin_user, a.db, owner_pw, app_pw, dict(os.environ))
    print(f"provisioned {OWNER} (owner) and {APP} (runtime) in {a.db}")


if __name__ == "__main__":
    main()
