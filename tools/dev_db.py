"""Project-local PostgreSQL 16 for development (loopback only, SCRAM auth, own data dir/port/role/secret).
Binaries come from the pinned `pixeltable-pgserver` wheel. Not shared with any other project.
Usage: python tools/dev_db.py start|stop|status|uri     (secrets live in .local/secrets, git-ignored)"""
import secrets
import subprocess
import sys
import time
from pathlib import Path

import pixeltable_pgserver

ROOT = Path(__file__).resolve().parent.parent
BIN = Path(pixeltable_pgserver.__file__).parent / "pginstall" / "bin"
DATA = ROOT / ".local" / "pg16"
SECRETS = ROOT / ".local" / "secrets"
PORT = 54329
DB, ROLE = "pharmacortex", "pharmacortex_app"


def run(exe: str, *args: str, check: bool = True, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([str(BIN / f"{exe}.exe"), *args], check=check, capture_output=True, text=True, env=env)


def secret(name: str) -> str:
    SECRETS.mkdir(parents=True, exist_ok=True)
    f = SECRETS / name
    if not f.exists():
        f.write_text(secrets.token_urlsafe(24))
    return f.read_text().strip()


def running() -> bool:
    return DATA.exists() and run("pg_ctl", "status", "-D", str(DATA), check=False).returncode == 0


def uri() -> str:
    return f"postgresql://{ROLE}:{secret('db_app_password')}@127.0.0.1:{PORT}/{DB}"


def start() -> None:
    if not DATA.exists():
        pw = SECRETS / "pg_superuser.pw"
        secret("pg_superuser.pw")
        run("initdb", "-D", str(DATA), "-U", "pharmacortex_admin", "--auth=scram-sha-256", f"--pwfile={pw}", "-E", "UTF8")
    if not running():
        log = ROOT / ".local" / "pg16.log"
        subprocess.Popen([str(BIN / "pg_ctl.exe"), "start", "-D", str(DATA), "-w", "-l", str(log), "-o", f"-h 127.0.0.1 -p {PORT} -c listen_addresses=127.0.0.1"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS).wait(timeout=60)
    env = {"PGPASSWORD": secret("pg_superuser.pw"), "SYSTEMROOT": "C:\\Windows"}
    base = ["-h", "127.0.0.1", "-p", str(PORT), "-U", "pharmacortex_admin", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-q", "-t", "-A"]
    have = run("psql", *base, "-c", f"select 1 from pg_roles where rolname='{ROLE}'", env=env).stdout.strip()
    if not have:
        run("psql", *base, "-c", f"create role {ROLE} login password '{secret('db_app_password')}' nosuperuser nocreatedb nocreaterole", env=env)
    if not run("psql", *base, "-c", f"select 1 from pg_database where datname='{DB}'", env=env).stdout.strip():
        run("psql", *base, "-c", f"create database {DB} owner {ROLE}", env=env)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "start":
        start(); print("started: 127.0.0.1:%d db=%s role=%s" % (PORT, DB, ROLE))
    elif cmd == "stop":
        run("pg_ctl", "stop", "-D", str(DATA), "-m", "fast", check=False); print("stopped")
    elif cmd == "uri":
        print(uri())
    else:
        print("running" if running() else "stopped")
